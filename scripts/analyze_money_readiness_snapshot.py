#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any


def _latest(root: Path, pattern: str) -> Path | None:
    candidates = [path for path in root.glob(pattern) if path.is_file()]
    if not candidates:
        return None
    return max(candidates, key=lambda path: (path.stat().st_mtime_ns, path.name))


def _latest_cycle_artifact(root: Path) -> Path | None:
    candidates = [
        path
        for path in root.glob("cycle-*.json")
        if path.is_file() and not path.name.endswith(".complete.json")
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda path: (path.stat().st_mtime_ns, path.name))


def _read_json(path: Path | None) -> Mapping[str, Any]:
    if path is None:
        return {}
    try:
        with path.open("r", encoding="utf-8") as fh:
            payload = json.load(fh)
    except (OSError, json.JSONDecodeError):
        return {"_read_error": str(path)}
    return payload if isinstance(payload, Mapping) else {}


def _as_int(payload: Mapping[str, Any], key: str) -> int:
    value = payload.get(key, 0)
    return int(value) if isinstance(value, int | float) and not isinstance(value, bool) else 0


def _as_dict(payload: Mapping[str, Any], key: str) -> dict[str, Any]:
    value = payload.get(key, {})
    return dict(value) if isinstance(value, Mapping) else {}



def _build_decision_review(
    *,
    cross_venue_outcome_arbitrage: Mapping[str, Any],
    cross_venue_ev: Mapping[str, Any],
    hyperliquid_probability: Mapping[str, Any],
    cycle_summary: Mapping[str, Any],
    shadow_execution_replay: Mapping[str, Any],
) -> dict[str, Any]:
    blockers: list[str] = []

    exact_pair_count = _as_int(cross_venue_outcome_arbitrage, "exact_pair_count")
    source_exact_pair_count = _as_int(cross_venue_ev, "source_exact_pair_count")
    if exact_pair_count <= 0 and source_exact_pair_count <= 0:
        blockers.append("no_exact_cross_venue_pairs")

    if _as_int(hyperliquid_probability, "probability_provenance_ready_count") <= 0:
        blockers.append("no_trusted_probability_provenance")

    fee_ready = bool(cross_venue_outcome_arbitrage.get("fee_provenance_ready", False))
    if (
        not fee_ready
        or _as_int(cross_venue_outcome_arbitrage, "fee_provenance_blocked_count") > 0
        or _as_int(cross_venue_ev, "fee_provenance_blocked_count") > 0
    ):
        blockers.append("fee_provenance_not_ready")

    if (
        not bool(cycle_summary.get("quote_book_freshness_ready", False))
        or bool(cycle_summary.get("quote_book_freshness_row_issue_counts"))
        or _as_int(shadow_execution_replay, "quote_freshness_blocked_count") > 0
    ):
        blockers.append("quote_book_freshness_not_ready")

    if _as_int(cycle_summary, "execution_replay_fill_qualified_count") <= 0:
        blockers.append("execution_replay_no_fill_qualified_rows")

    if _as_int(cross_venue_ev, "positive_after_cost_count") <= 0:
        blockers.append("no_positive_after_cost_ev")

    if _as_int(cycle_summary, "live_submit_attempts_in_cycle") > 0 or _as_int(cycle_summary, "executions_submitted") > 0:
        blockers.append("unexpected_live_execution_activity")

    status = "blocked_before_observe_tuning_review" if blockers else "ready_for_observe_tuning_review"
    return {
        "version": 1,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "live_execution_authorized": False,
        "runtime_policy_changed": False,
        "status": status,
        "can_tune_observe_thresholds": not blockers,
        "can_review_for_paper_monetization": not blockers,
        "blockers": blockers,
        "recommended_next_action": (
            "fix_evidence_blockers_before_threshold_tuning"
            if blockers
            else "review_thresholds_in_advisory_mode_only"
        ),
    }

def build_summary(artifacts_dir: Path) -> dict[str, Any]:
    outcome_path = _latest(artifacts_dir, "cross-venue-outcome-arbitrage-cycle-*.json")
    ev_path = _latest(artifacts_dir, "cross-venue-ev-cycle-*.json")
    probability_path = _latest(artifacts_dir, "hyperliquid-probability-cycle-*.json")
    shadow_replay_path = _latest(artifacts_dir, "shadow-execution-replay-cycle-*.json")
    cycle_path = _latest_cycle_artifact(artifacts_dir)

    outcome = _read_json(outcome_path)
    ev = _read_json(ev_path)
    probability = _read_json(probability_path)
    shadow_replay = _read_json(shadow_replay_path)
    cycle = _read_json(cycle_path)
    shadow_replay_summary = _as_dict(shadow_replay, "summary")

    cross_venue_outcome_arbitrage = {
        "candidate_pair_count": _as_int(outcome, "candidate_pair_count"),
        "pair_count": _as_int(outcome, "pair_count"),
        "prefiltered_pair_count": _as_int(outcome, "prefiltered_pair_count"),
        "prefilter_blocker_counts": _as_dict(outcome, "prefilter_blocker_counts"),
        "exact_pair_count": _as_int(outcome, "exact_pair_count"),
        "opportunity_count": _as_int(outcome, "opportunity_count"),
        "blocked_reason_counts": _as_dict(outcome, "blocked_reason_counts"),
        "non_exact_reason_counts": _as_dict(outcome, "non_exact_reason_counts"),
        "fee_state_counts": _as_dict(outcome, "fee_state_counts"),
        "fee_provenance_ready": bool(outcome.get("fee_provenance_ready", False)),
        "fee_provenance_blocked_count": _as_int(outcome, "fee_provenance_blocked_count"),
    }
    cross_venue_ev = {
        "source_pair_count": _as_int(ev, "source_pair_count"),
        "source_exact_pair_count": _as_int(ev, "source_exact_pair_count"),
        "ev_available_count": _as_int(ev, "ev_available_count"),
        "positive_after_cost_count": _as_int(ev, "positive_after_cost_count"),
        "source_blocked_reason_counts": _as_dict(ev, "source_blocked_reason_counts"),
        "coverage_reason_counts": _as_dict(ev, "coverage_reason_counts"),
        "fee_state_counts": _as_dict(ev, "fee_state_counts"),
        "fee_provenance_blocked_count": _as_int(ev, "fee_provenance_blocked_count"),
        "requires_fee_provenance": bool(ev.get("requires_fee_provenance", False)),
    }
    hyperliquid_probability = {
        "available_count": _as_int(probability, "available_count"),
        "unavailable_reason_counts": _as_dict(probability, "unavailable_reason_counts"),
        "probability_provenance_ready_count": _as_int(probability, "probability_provenance_ready_count"),
        "probability_input_source_counts": _as_dict(probability, "probability_input_source_counts"),
        "runtime_policy_probability_bridge_enabled": bool(
            probability.get("runtime_policy_probability_bridge_enabled", False)
        ),
    }
    cycle_summary = {
        "quote_book_freshness_ready": bool(cycle.get("quote_book_freshness_ready", False)),
        "quote_book_freshness_row_issue_counts": _as_dict(cycle, "quote_book_freshness_row_issue_counts"),
        "forecast_probability_available_count": _as_int(cycle, "advisory_forecast_probability_available_count"),
        "forecast_probability_unavailable_reason_counts": _as_dict(
            cycle, "advisory_forecast_probability_unavailable_reason_counts"
        ),
        "execution_replay_total_count": _as_int(cycle, "execution_replay_total_count"),
        "execution_replay_fill_qualified_count": _as_int(cycle, "execution_replay_fill_qualified_count"),
        "shadow_pnl_observation_count": _as_int(cycle, "shadow_pnl_observation_count"),
        "live_submit_attempts_in_cycle": _as_int(cycle, "live_submit_attempts_in_cycle"),
        "executions_submitted": _as_int(cycle, "executions_submitted"),
    }
    shadow_execution_replay = {
        "quote_freshness_blocked_count": _as_int(
            shadow_replay_summary,
            "execution_replay_quote_freshness_blocked_count",
        ),
        "quote_from_future_count": _as_int(shadow_replay_summary, "execution_replay_quote_from_future_count"),
        "quote_stale_count": _as_int(shadow_replay_summary, "execution_replay_quote_stale_count"),
        "quote_age_missing_count": _as_int(
            shadow_replay_summary,
            "execution_replay_quote_age_missing_count",
        ),
        "quote_freshness_reason_counts": _as_dict(
            shadow_replay_summary,
            "execution_replay_quote_freshness_reason_counts",
        ),
    }
    decision_review = _build_decision_review(
        cross_venue_outcome_arbitrage=cross_venue_outcome_arbitrage,
        cross_venue_ev=cross_venue_ev,
        hyperliquid_probability=hyperliquid_probability,
        cycle_summary=cycle_summary,
        shadow_execution_replay=shadow_execution_replay,
    )

    return {
        "artifacts_dir": str(artifacts_dir),
        "latest_artifacts": {
            "cycle": cycle_path.name if cycle_path else None,
            "cross_venue_outcome_arbitrage": outcome_path.name if outcome_path else None,
            "cross_venue_ev": ev_path.name if ev_path else None,
            "hyperliquid_probability": probability_path.name if probability_path else None,
            "shadow_execution_replay": shadow_replay_path.name if shadow_replay_path else None,
        },
        "cross_venue_outcome_arbitrage": cross_venue_outcome_arbitrage,
        "cross_venue_ev": cross_venue_ev,
        "hyperliquid_probability": hyperliquid_probability,
        "cycle_summary": cycle_summary,
        "shadow_execution_replay": shadow_execution_replay,
        "decision_review": decision_review,
        "safety": {
            "advisory_only": True,
            "live_authorized": False,
            "script_generates_signals": False,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Summarize current observe money-readiness blockers.")
    parser.add_argument("--artifacts-dir", type=Path, default=Path("data/observe/artifacts"))
    parser.add_argument("--pretty", action="store_true")
    args = parser.parse_args()
    summary = build_summary(args.artifacts_dir)
    print(json.dumps(summary, ensure_ascii=False, indent=2 if args.pretty else None, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
