from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict, is_dataclass

SCHEMA_VERSION = "phase3_family_governance_table_v1"
GATE_VERSION = "phase3_profitability_replay_bridge_v1"
DEFAULT_MIN_CATEGORY_REPLAY_QUALIFIED_ROWS = 3
DEFAULT_MIN_CATEGORY_INDEPENDENT_CYCLES = 3
DEFAULT_MIN_CATEGORY_INDEPENDENT_DAYS = 1
DEFAULT_MIN_CATEGORY_MARKET_FAMILIES = 1
_TRUSTED_CATEGORY_SOURCES = frozenset(
    {
        "polymarket_tags",
        "polymarket_api_metadata",
        "venue_metadata",
        "manual_verified_metadata",
    }
)
_UNTRUSTED_CATEGORY_SOURCE_HINTS = ("title", "heuristic", "guess", "inferred")

_LABEL_ORDER = {
    "advisory_allowlist_review": 0,
    "advisory_kill_review": 1,
    "advisory_suppressed": 2,
    "advisory_positive_watch": 3,
    "advisory_monitor_only": 4,
    "insufficient_evidence": 5,
}


def _as_mapping(value: object) -> Mapping[str, object]:
    if isinstance(value, Mapping):
        return value
    to_dict = getattr(value, "to_dict", None)
    if callable(to_dict):
        result = to_dict()
        if isinstance(result, Mapping):
            return result
    if is_dataclass(value) and not isinstance(value, type):
        result = asdict(value)
        if isinstance(result, Mapping):
            return result
    return {}


def _string(value: object, default: str = "") -> str:
    if value is None:
        return default
    text = str(value).strip()
    return text or default


def _string_list(value: object) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        text = value.strip()
        return (text,) if text else ()
    if isinstance(value, Sequence):
        out: list[str] = []
        for item in value:
            text = _string(item)
            if text:
                out.append(text)
        return tuple(out)
    return ()


def _dedup(values: Sequence[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    out: list[str] = []
    for value in values:
        text = value.strip()
        if text and text not in seen:
            seen.add(text)
            out.append(text)
    return tuple(out)


def _normalize_family(value: object) -> str:
    text = _string(value, "unknown")
    while text.startswith("family:"):
        text = text[len("family:") :]
    return text or "unknown"


def _coerce_rows(value: object) -> tuple[Mapping[str, object], ...]:
    if value is None or isinstance(value, (str, bytes)):
        return ()
    if isinstance(value, Sequence):
        return tuple(row for item in value if (row := _as_mapping(item)))
    return ()


def _coerce_named_rows(value: object, *, artifact_name: str, strict_schema: bool = False) -> tuple[Mapping[str, object], ...]:
    if not strict_schema:
        return _coerce_rows(value)
    if value is None:
        return ()
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise ValueError(f"artifact_schema_violation:{artifact_name}:not_sequence")
    rows: list[Mapping[str, object]] = []
    for index, item in enumerate(value, start=1):
        row = _as_mapping(item)
        if not row:
            raise ValueError(f"artifact_schema_violation:{artifact_name}:row={index}:non_object")
        rows.append(row)
    return tuple(rows)


def _declared_count(payload: Mapping[str, object], key: str) -> int | None:
    value = payload.get(key)
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"artifact_row_count_invalid:{key}")
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    raise ValueError(f"artifact_row_count_invalid:{key}")


def _enforce_declared_count(
    payload: Mapping[str, object],
    *,
    row_key: str,
    count_key: str,
    actual: int,
) -> None:
    declared = _declared_count(payload, count_key)
    if declared is None:
        return
    if declared != actual:
        raise ValueError(f"artifact_row_count_mismatch:{row_key}:declared={declared}:actual={actual}")


def _source_payload(value: object) -> Mapping[str, object]:
    return _as_mapping(value)


def _profitability_rows(payload: Mapping[str, object], *, strict_schema: bool = False) -> dict[str, Mapping[str, object]]:
    rows: dict[str, Mapping[str, object]] = {}
    source_rows = _coerce_named_rows(
        payload.get("family_profitability_scorecards"),
        artifact_name="family_profitability_scorecards",
        strict_schema=strict_schema,
    )
    if strict_schema:
        _enforce_declared_count(
            payload,
            row_key="family_profitability_scorecards",
            count_key="family_profitability_scorecards_row_count",
            actual=len(source_rows),
        )
    for row in source_rows:
        rows[_normalize_family(row.get("family"))] = row
    return rows


def _replay_rows(payload: Mapping[str, object], *, strict_schema: bool = False) -> dict[str, Mapping[str, object]]:
    rows: dict[str, Mapping[str, object]] = {}
    source_rows = _coerce_named_rows(
        payload.get("family_rollups"),
        artifact_name="family_rollups",
        strict_schema=strict_schema,
    )
    if strict_schema:
        _enforce_declared_count(
            payload,
            row_key="family_rollups",
            count_key="family_rollups_row_count",
            actual=len(source_rows),
        )
    for row in source_rows:
        rows[_normalize_family(row.get("family"))] = row
    return rows


def _int_field(row: Mapping[str, object] | None, key: str, default: int = 0) -> int:
    if row is None:
        return default
    value = row.get(key)
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        text = value.strip()
        if text.lstrip("-").isdigit():
            return int(text)
    return default


def _category_key(value: object) -> str:
    return _string(value, "unknown")


def _category_source_key(value: object) -> str:
    return _string(value, "missing")


def _category_source_trust(source: str) -> tuple[bool, str]:
    if source == "missing":
        return False, "missing_category_source"
    lowered = source.lower()
    if lowered in _TRUSTED_CATEGORY_SOURCES:
        return True, "trusted_category_metadata"
    if any(hint in lowered for hint in _UNTRUSTED_CATEGORY_SOURCE_HINTS):
        return False, "untrusted_title_or_heuristic_source"
    return False, "untrusted_category_source"


def _category_readiness_rows(
    payload: Mapping[str, object],
    *,
    strict_schema: bool = False,
) -> dict[tuple[str, str], dict[str, object]]:
    readiness: dict[tuple[str, str], dict[str, object]] = {}
    source_rows = _coerce_named_rows(
        payload.get("category_rollups"),
        artifact_name="category_rollups",
        strict_schema=strict_schema,
    )
    if strict_schema:
        _enforce_declared_count(
            payload,
            row_key="category_rollups",
            count_key="category_rollups_row_count",
            actual=len(source_rows),
        )
    for row in source_rows:
        category = _category_key(row.get("market_category"))
        source = _category_source_key(row.get("market_category_source"))
        source_trusted, source_trust_label = _category_source_trust(source)
        replay_fill_qualified_count = _int_field(row, "replay_fill_qualified_count")
        independent_cycle_count = _int_field(row, "independent_cycle_count")
        independent_day_count = _int_field(row, "independent_day_count")
        market_family_count = _int_field(row, "market_family_count")
        min_replay_rows_met = replay_fill_qualified_count >= DEFAULT_MIN_CATEGORY_REPLAY_QUALIFIED_ROWS
        blockers: list[str] = []
        if not source_trusted:
            blockers.append("missing_category_source" if source_trust_label == "missing_category_source" else "untrusted_category_source")
        if row.get("advisory_only") is not True:
            blockers.append("category_source_not_advisory_only")
        if row.get("not_for_runtime_policy") is not True:
            blockers.append("category_source_not_for_runtime_policy")
        if not min_replay_rows_met:
            blockers.append("min_replay_qualified_rows")
        if independent_cycle_count < DEFAULT_MIN_CATEGORY_INDEPENDENT_CYCLES:
            blockers.append("min_independent_cycle_count")
        if independent_day_count < DEFAULT_MIN_CATEGORY_INDEPENDENT_DAYS:
            blockers.append("min_independent_day_count")
        if market_family_count < DEFAULT_MIN_CATEGORY_MARKET_FAMILIES:
            blockers.append("min_market_family_count")
        category_repeatability_met = not blockers
        readiness[(category, source)] = {
            "market_category": category,
            "market_category_source": source,
            "category_source_trusted": source_trusted,
            "category_source_trust_label": source_trust_label,
            "min_replay_qualified_rows_met": min_replay_rows_met,
            "category_repeatability_met": category_repeatability_met,
            "category_repeatability_blockers": blockers,
            "replay_fill_qualified_count": replay_fill_qualified_count,
            "independent_cycle_count": independent_cycle_count,
            "independent_day_count": independent_day_count,
            "market_family_count": market_family_count,
            "advisory_only": True,
            "not_for_runtime_policy": True,
        }
    return readiness


def _strategy_taxonomy_rows(
    payload: Mapping[str, object],
    *,
    strict_schema: bool = False,
) -> dict[str, Mapping[str, object]]:
    rows: dict[str, Mapping[str, object]] = {}
    source_rows = _coerce_named_rows(
        payload.get("strategy_taxonomy_rows"),
        artifact_name="strategy_taxonomy_rows",
        strict_schema=strict_schema,
    )
    if strict_schema:
        _enforce_declared_count(
            payload,
            row_key="strategy_taxonomy_rows",
            count_key="strategy_taxonomy_rows_row_count",
            actual=len(source_rows),
        )
    for row in source_rows:
        rows[_normalize_family(row.get("family"))] = row
    return rows


def _bool_field(row: Mapping[str, object] | None, key: str, default: bool = False) -> bool:
    if row is None:
        return default
    return row.get(key) is True


def _row_string(row: Mapping[str, object] | None, key: str, default: str = "") -> str:
    if row is None:
        return default
    return _string(row.get(key), default)


def _row_list(row: Mapping[str, object] | None, key: str) -> tuple[str, ...]:
    if row is None:
        return ()
    return _string_list(row.get(key))


def _row_mapping(row: Mapping[str, object] | None, key: str) -> Mapping[str, object]:
    if row is None:
        return {}
    value = row.get(key)
    return value if isinstance(value, Mapping) else {}


def _family_segment_stability(
    *,
    market_category: str,
    strategy_taxonomy_row: Mapping[str, object] | None,
) -> tuple[dict[str, object], tuple[str, ...]]:
    qualified_rows_by_category = dict(_row_mapping(strategy_taxonomy_row, "qualified_rows_by_category"))
    lcb_by_category = _float_mapping(strategy_taxonomy_row, "lower_confidence_bound_net_ev_bps_by_category")
    if not lcb_by_category:
        lcb_by_category = _float_mapping(strategy_taxonomy_row, "category_lcb_net_ev_bps_by_category")
    category_entropy = _optional_float_field(strategy_taxonomy_row, "category_entropy")
    blockers: list[str] = []
    if qualified_rows_by_category:
        family_category_replay_rows = _int_field(qualified_rows_by_category, market_category)
        if family_category_replay_rows < DEFAULT_MIN_CATEGORY_REPLAY_QUALIFIED_ROWS:
            blockers.append("family_min_replay_qualified_rows")
    if market_category != "unknown" and market_category in lcb_by_category and lcb_by_category[market_category] <= 0.0:
        blockers.append("family_category_lcb_not_positive")
    if len(lcb_by_category) > 1 and any(
        category != market_category and lcb <= 0.0 for category, lcb in lcb_by_category.items()
    ):
        blockers.append("unstable_category_subsegment_lcb")
    if len(qualified_rows_by_category) > 1 and any(
        _int_field(qualified_rows_by_category, category) < DEFAULT_MIN_CATEGORY_REPLAY_QUALIFIED_ROWS
        for category in qualified_rows_by_category
    ):
        blockers.append("sparse_category_subsegment_rows")
    evidence = {
        "category_entropy": category_entropy,
        "qualified_rows_by_category": qualified_rows_by_category,
        "category_lcb_net_ev_bps_by_category": lcb_by_category,
        "segment_stability_blockers": list(_dedup(blockers)),
    }
    return evidence, _dedup(blockers)


def _family_category_repeatability(
    *,
    market_category: str,
    strategy_taxonomy_row: Mapping[str, object] | None,
) -> tuple[bool, tuple[str, ...], dict[str, object]]:
    evidence, blockers = _family_segment_stability(
        market_category=market_category,
        strategy_taxonomy_row=strategy_taxonomy_row,
    )
    if strategy_taxonomy_row is None:
        return True, (), evidence
    blocker_list = list(blockers)
    dominant_category = _category_key(strategy_taxonomy_row.get("dominant_category"))
    if dominant_category != "unknown" and market_category != "unknown" and dominant_category != market_category:
        blocker_list.append("family_dominant_category_mismatch")
    final_blockers = _dedup(blocker_list)
    return not final_blockers, final_blockers, evidence


def _float_field(row: Mapping[str, object] | None, key: str, default: float = 0.0) -> float:
    if row is None:
        return default
    value = row.get(key)
    if isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return default
    return default


def _optional_float_field(row: Mapping[str, object] | None, key: str) -> float | None:
    if row is None:
        return None
    value = row.get(key)
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return None
    return None


def _float_mapping(row: Mapping[str, object] | None, key: str) -> dict[str, float]:
    if row is None:
        return {}
    value = row.get(key)
    if not isinstance(value, Mapping):
        return {}
    out: dict[str, float] = {}
    for raw_key, raw_value in value.items():
        if isinstance(raw_value, bool):
            continue
        if isinstance(raw_value, (int, float)):
            out[_category_key(raw_key)] = float(raw_value)
            continue
        if isinstance(raw_value, str):
            try:
                out[_category_key(raw_key)] = float(raw_value.strip())
            except ValueError:
                pass
    return out


def _operator_caution_notes(
    strategy_taxonomy_row: Mapping[str, object] | None,
    *,
    segment_stability_blockers: Sequence[str] = (),
) -> tuple[str, ...]:
    if strategy_taxonomy_row is None:
        return ()
    label = _row_string(
        strategy_taxonomy_row,
        "strategy_taxonomy_label",
        "uncategorized_insufficient_evidence",
    )
    notes: list[str] = ["leaderboard_pnl_is_taxonomy_not_proof"]
    if label == "high_conviction_sparse":
        notes.append("positive_result_is_sparse_high_conviction_anecdote")
    if label == "systematic_volume":
        notes.append("systematic_volume_still_requires_repeatability_and_ev_review")
    if _float_field(strategy_taxonomy_row, "dominant_category_share") >= 0.8:
        notes.append("positive_result_dominated_by_single_category")
    notes.extend(
        f"segment_stability_blocker:{blocker}"
        for blocker in tuple(_row_list(strategy_taxonomy_row, "segment_stability_blockers"))
        + tuple(segment_stability_blockers)
    )
    return _dedup(notes)


def _gate_results(*, blockers: Sequence[str]) -> dict[str, bool]:
    blocker_set = set(blockers)
    return {
        "profitability_source_advisory": "profitability_source_not_advisory_only" not in blocker_set
        and "profitability_payload_not_advisory_only" not in blocker_set,
        "profitability_source_not_runtime": "profitability_source_not_for_runtime_policy" not in blocker_set
        and "profitability_payload_not_for_runtime_policy" not in blocker_set,
        "replay_source_advisory": "replay_source_not_advisory_only" not in blocker_set
        and "replay_payload_not_advisory_only" not in blocker_set,
        "replay_source_not_runtime": "replay_source_not_for_runtime_policy" not in blocker_set
        and "replay_payload_not_for_runtime_policy" not in blocker_set,
        "profitability_live_readiness_clear": "profitability_live_readiness_blocked" not in blocker_set,
        "replay_oos_evidence_present": "missing_replay_oos_evidence" not in blocker_set,
        "replay_oos_evidence_complete": "replay_oos_evidence_incomplete" not in blocker_set,
        "category_readiness_met": "category_repeatability_blocked" not in blocker_set
        and "missing_family_market_category" not in blocker_set
        and "missing_category_source" not in blocker_set
        and "untrusted_category_source" not in blocker_set
        and "untrusted_title_or_heuristic_source" not in blocker_set
        and "missing_category_readiness" not in blocker_set
        and "category_source_mismatch" not in blocker_set
        and "family_category_repeatability_blocked" not in blocker_set,
        "phase2_closeout_ready": "phase2_closeout_blocked" not in blocker_set,
        "replay_segment_candidate": "replay_segment_not_candidate_phase3_governance" not in blocker_set,
        "family_not_suppressed": "replay_family_suppressed" not in blocker_set,
        "not_negative_edge": "negative_resolution_profitability" not in blocker_set
        and "negative_profitability_scorecard" not in blocker_set,
    }


def _label_and_action(
    *,
    profitability_label: str,
    replay_segment_label: str,
    replay_suppression_label: str,
    blockers: Sequence[str],
) -> tuple[str, str]:
    blocker_set = set(blockers)
    if (
        "profitability_source_not_advisory_only" in blocker_set
        or "profitability_source_not_for_runtime_policy" in blocker_set
        or "profitability_payload_not_advisory_only" in blocker_set
        or "profitability_payload_not_for_runtime_policy" in blocker_set
        or "replay_source_not_advisory_only" in blocker_set
        or "replay_source_not_for_runtime_policy" in blocker_set
        or "replay_payload_not_advisory_only" in blocker_set
        or "replay_payload_not_for_runtime_policy" in blocker_set
        or "missing_profitability_scorecard" in blocker_set
        or "missing_replay_oos_evidence" in blocker_set
        or "missing_replay_family_rollup" in blocker_set
        or "replay_oos_evidence_incomplete" in blocker_set
        or "phase2_closeout_blocked" in blocker_set
    ):
        return "insufficient_evidence", "keep_monitor_only_pending_clean_evidence"
    if "negative_resolution_profitability" in blocker_set or "negative_profitability_scorecard" in blocker_set:
        return "advisory_kill_review", "advisory_review_for_kill_or_deprioritize"
    if "replay_family_suppressed" in blocker_set:
        return "advisory_suppressed", "advisory_suppress_pending_explicit_rehabilitation"
    if (
        profitability_label == "candidate_live_canary"
        and replay_segment_label == "candidate_phase3_governance"
        and replay_suppression_label == "not_suppressed_candidate_watch"
        and not blocker_set
    ):
        return "advisory_allowlist_review", "advisory_review_for_future_allowlist_only"
    if profitability_label in {"candidate_live_canary", "positive_watch"}:
        return "advisory_positive_watch", "keep_paper_watch_pending_gate_clearance"
    if profitability_label == "noisy_monitor":
        return "advisory_monitor_only", "keep_monitor_only_for_noisy_evidence"
    return "insufficient_evidence", "keep_monitor_only_pending_clean_evidence"


def _build_row(
    family: str,
    *,
    profitability_payload: Mapping[str, object],
    profitability_row: Mapping[str, object] | None,
    replay_payload: Mapping[str, object] | None,
    replay_row: Mapping[str, object] | None,
    category_readiness_by_category: Mapping[tuple[str, str], Mapping[str, object]],
    strategy_taxonomy_row: Mapping[str, object] | None,
) -> dict[str, object]:
    blockers: list[str] = []

    if profitability_row is None:
        blockers.append("missing_profitability_scorecard")
    else:
        if not _bool_field(profitability_row, "advisory_only"):
            blockers.append("profitability_source_not_advisory_only")
        if not _bool_field(profitability_row, "not_for_runtime_policy"):
            blockers.append("profitability_source_not_for_runtime_policy")
    if profitability_payload.get("profitability_advisory_only") is not True:
        blockers.append("profitability_payload_not_advisory_only")
    if profitability_payload.get("profitability_not_for_runtime_policy") is not True:
        blockers.append("profitability_payload_not_for_runtime_policy")

    if replay_payload is None:
        blockers.append("missing_replay_oos_evidence")
    else:
        if replay_payload.get("advisory_only") is not True:
            blockers.append("replay_payload_not_advisory_only")
        if replay_payload.get("not_for_runtime_policy") is not True:
            blockers.append("replay_payload_not_for_runtime_policy")
        if replay_payload.get("evidence_complete") is not True:
            blockers.append("replay_oos_evidence_incomplete")
        if _string(replay_payload.get("phase2_closeout_label")) != "phase2_candidate_ready_for_phase3_governance":
            blockers.append("phase2_closeout_blocked")
        blockers.extend(_string_list(replay_payload.get("phase2_closeout_blockers")))
        if replay_row is None:
            blockers.append("missing_replay_family_rollup")
        else:
            if not _bool_field(replay_row, "advisory_only"):
                blockers.append("replay_source_not_advisory_only")
            if not _bool_field(replay_row, "not_for_runtime_policy"):
                blockers.append("replay_source_not_for_runtime_policy")

    profitability_label = _row_string(profitability_row, "profitability_label", "missing")
    profitability_gate_failures = _row_list(profitability_row, "gate_failures")
    profitability_live_readiness_blockers = _row_list(profitability_row, "live_readiness_blockers")
    if profitability_label == "negative_edge_kill":
        blockers.append("negative_profitability_scorecard")
    if profitability_live_readiness_blockers:
        blockers.append("profitability_live_readiness_blocked")
    blockers.extend(profitability_gate_failures)
    blockers.extend(profitability_live_readiness_blockers)

    replay_segment_label = _row_string(replay_row, "segment_scorecard_label", "missing")
    replay_segment_blockers = _row_list(replay_row, "segment_scorecard_blockers")
    if replay_row is not None and replay_segment_label != "candidate_phase3_governance":
        blockers.append("replay_segment_not_candidate_phase3_governance")
    blockers.extend(replay_segment_blockers)

    replay_suppression_label = _row_string(replay_row, "family_suppression_label", "missing")
    replay_suppression_reasons = _row_list(replay_row, "family_suppression_reasons")
    if replay_suppression_label == "suppress_negative_edge":
        blockers.append("negative_resolution_profitability")
    elif replay_row is not None and replay_suppression_label not in {
        "not_suppressed_candidate_watch",
        "monitor_only_pending_clean_replay",
    }:
        blockers.append("replay_family_suppressed")
    blockers.extend(replay_suppression_reasons)

    market_category = _category_key(
        _row_string(profitability_row, "market_category") or _row_string(replay_row, "market_category")
    )
    market_category_source = _category_source_key(
        _row_string(profitability_row, "market_category_source")
        or _row_string(replay_row, "market_category_source")
    )
    category_readiness = category_readiness_by_category.get((market_category, market_category_source))
    category_source_trusted, category_source_trust_label = _category_source_trust(market_category_source)
    has_other_source_readiness = any(
        category == market_category and source != market_category_source
        for category, source in category_readiness_by_category
    )
    if not category_source_trusted:
        blockers.append("missing_category_source" if category_source_trust_label == "missing_category_source" else "untrusted_category_source")
    if market_category == "unknown":
        category_blockers = ("missing_family_market_category",)
        blockers.append("missing_family_market_category")
    elif category_readiness is None and has_other_source_readiness:
        category_blockers = ("category_source_mismatch",)
        blockers.append("category_source_mismatch")
    elif category_readiness is None:
        category_blockers = ("missing_category_readiness",)
        blockers.append("missing_category_readiness")
    else:
        category_blockers = tuple(_string_list(category_readiness.get("category_repeatability_blockers")))
        if category_readiness.get("category_repeatability_met") is not True:
            blockers.append("category_repeatability_blocked")
        blockers.extend(category_blockers)
    category_repeatability_met = category_readiness is not None and category_readiness.get("category_repeatability_met") is True
    family_category_repeatability_met, family_category_blockers, segment_stability_evidence = _family_category_repeatability(
        market_category=market_category,
        strategy_taxonomy_row=strategy_taxonomy_row,
    )
    if not family_category_repeatability_met:
        blockers.append("family_category_repeatability_blocked")
    blockers.extend(family_category_blockers)

    gate_failures = _dedup(blockers)
    governance_label, governance_action = _label_and_action(
        profitability_label=profitability_label,
        replay_segment_label=replay_segment_label,
        replay_suppression_label=replay_suppression_label,
        blockers=gate_failures,
    )

    return {
        "family": family,
        "profitability_label": profitability_label,
        "profitability_gate_failures": list(profitability_gate_failures),
        "profitability_live_readiness_blockers": list(profitability_live_readiness_blockers),
        "replay_paper_evidence_label": _row_string(replay_row, "paper_evidence_label", "missing"),
        "replay_segment_scorecard_label": replay_segment_label,
        "replay_segment_scorecard_blockers": list(replay_segment_blockers),
        "replay_family_suppression_label": replay_suppression_label,
        "replay_family_suppression_reasons": list(replay_suppression_reasons),
        "replay_phase2_closeout_label": _string(
            replay_payload.get("phase2_closeout_label") if replay_payload else None,
            "missing",
        ),
        "market_category": market_category,
        "market_category_source": market_category_source,
        "category_source_trusted": category_source_trusted,
        "category_source_trust_label": category_source_trust_label,
        "category_repeatability_met": category_repeatability_met,
        "category_repeatability_blockers": list(category_blockers),
        "family_category_repeatability_met": family_category_repeatability_met,
        "family_category_repeatability_blockers": list(family_category_blockers),
        "candidate_count": _int_field(profitability_row, "candidate_count"),
        "fill_qualified_count": _int_field(replay_row, "fill_qualified_count"),
        "resolved_count": _int_field(replay_row, "resolved_count"),
        "mean_net_ev_bps": _optional_float_field(profitability_row, "mean_net_ev_bps"),
        "median_net_ev_bps": _optional_float_field(profitability_row, "median_net_ev_bps"),
        "lcb_net_ev_bps": _optional_float_field(profitability_row, "lcb_net_ev_bps"),
        "capacity_at_size": _optional_float_field(profitability_row, "capacity_at_size"),
        "stale_rate": _optional_float_field(replay_row, "stale_rate"),
        "missing_cost_rate": _optional_float_field(replay_row, "missing_cost_rate"),
        "oos_win_rate": _optional_float_field(replay_row, "oos_win_rate"),
        "category_entropy": segment_stability_evidence["category_entropy"],
        "qualified_rows_by_category": segment_stability_evidence["qualified_rows_by_category"],
        "category_lcb_net_ev_bps_by_category": segment_stability_evidence[
            "category_lcb_net_ev_bps_by_category"
        ],
        "segment_stability_blockers": segment_stability_evidence["segment_stability_blockers"],
        "strategy_taxonomy_label": _row_string(
            strategy_taxonomy_row,
            "strategy_taxonomy_label",
            "uncategorized_insufficient_evidence",
        ),
        "strategy_taxonomy_advisory_only": _bool_field(strategy_taxonomy_row, "advisory_only", default=False),
        "strategy_taxonomy_not_for_runtime_policy": _bool_field(
            strategy_taxonomy_row,
            "not_for_runtime_policy",
            default=False,
        ),
        "strategy_taxonomy_segment_stability_blockers": list(
            _row_list(strategy_taxonomy_row, "segment_stability_blockers")
        ),
        "operator_caution_notes": list(
            _operator_caution_notes(
                strategy_taxonomy_row,
                segment_stability_blockers=segment_stability_evidence["segment_stability_blockers"],
            )
        ),
        "governance_label": governance_label,
        "governance_action": governance_action,
        "governance_gate_results": _gate_results(blockers=gate_failures),
        "governance_gate_failures": list(gate_failures),
        "advisory_only": True,
        "not_for_runtime_policy": True,
    }


def _sort_rows(rows: Sequence[dict[str, object]]) -> list[dict[str, object]]:
    return sorted(
        rows,
        key=lambda row: (
            _LABEL_ORDER.get(_string(row.get("governance_label")), 99),
            _string(row.get("family")),
        ),
    )


def _candidate_leaderboard_rows(rows: Sequence[Mapping[str, object]]) -> list[dict[str, object]]:
    rank = 0
    out: list[dict[str, object]] = []
    for row in rows:
        governance_label = _string(row.get("governance_label"), "insufficient_evidence")
        gate_clear = governance_label == "advisory_allowlist_review" and not _string_list(
            row.get("governance_gate_failures")
        )
        if gate_clear:
            rank += 1
            leaderboard_rank: int | None = rank
            leaderboard_bucket = "candidate_clear_for_advisory_review"
        else:
            leaderboard_rank = None
            leaderboard_bucket = f"excluded_{governance_label}"
        out.append(
            {
                "family": _string(row.get("family"), "unknown"),
                "leaderboard_rank": leaderboard_rank,
                "leaderboard_bucket": leaderboard_bucket,
                "governance_label": governance_label,
                "governance_action": _string(row.get("governance_action"), "missing"),
                "market_category": _string(row.get("market_category"), "unknown"),
                "market_category_source": _string(row.get("market_category_source"), "missing"),
                "category_source_trusted": row.get("category_source_trusted") is True,
                "category_repeatability_met": row.get("category_repeatability_met") is True,
                "family_category_repeatability_met": row.get("family_category_repeatability_met") is True,
                "candidate_count": _int_field(row, "candidate_count"),
                "fill_qualified_count": _int_field(row, "fill_qualified_count"),
                "resolved_count": _int_field(row, "resolved_count"),
                "mean_net_ev_bps": row.get("mean_net_ev_bps"),
                "median_net_ev_bps": row.get("median_net_ev_bps"),
                "lcb_net_ev_bps": row.get("lcb_net_ev_bps"),
                "capacity_at_size": row.get("capacity_at_size"),
                "stale_rate": row.get("stale_rate"),
                "missing_cost_rate": row.get("missing_cost_rate"),
                "oos_win_rate": row.get("oos_win_rate"),
                "readiness_label": governance_label,
                "readiness_blockers": list(_string_list(row.get("governance_gate_failures"))),
                "gate_clear": gate_clear,
                "review_or_block_reasons": list(_string_list(row.get("governance_gate_failures"))),
                "advisory_only": True,
                "not_for_runtime_policy": True,
            }
        )
    return out


def build_phase3_governance_artifacts(
    profitability_artifacts: object,
    replay_oos_artifacts: object | None,
    *,
    strict_schema: bool = False,
) -> dict[str, object]:
    """Build an advisory-only Phase 3 family governance bridge.

    This function intentionally returns review/watch/kill buckets only. It must not be
    interpreted as a runtime allowlist or readiness signal. In strict schema mode,
    source artifact row arrays must be sequences of object rows and any declared
    ``*_row_count`` counters must match the loaded rows before governance rows are built.
    """

    profitability_payload = _source_payload(profitability_artifacts)
    replay_payload = _source_payload(replay_oos_artifacts) if replay_oos_artifacts is not None else None
    profitability_by_family = _profitability_rows(profitability_payload, strict_schema=strict_schema)
    replay_by_family = _replay_rows(replay_payload or {}, strict_schema=strict_schema)
    category_readiness_by_category = _category_readiness_rows(profitability_payload, strict_schema=strict_schema)
    strategy_taxonomy_by_family = _strategy_taxonomy_rows(profitability_payload, strict_schema=strict_schema)
    families = sorted(set(profitability_by_family) | set(replay_by_family))

    rows = _sort_rows(
        [
            _build_row(
                family,
                profitability_payload=profitability_payload,
                profitability_row=profitability_by_family.get(family),
                replay_payload=replay_payload,
                replay_row=replay_by_family.get(family),
                category_readiness_by_category=category_readiness_by_category,
                strategy_taxonomy_row=strategy_taxonomy_by_family.get(family),
            )
            for family in families
        ]
    )

    leaderboard_rows = _candidate_leaderboard_rows(rows)

    def bucket(label: str) -> list[str]:
        return [_string(row["family"]) for row in rows if row.get("governance_label") == label]

    return {
        "phase3_governance_schema_version": SCHEMA_VERSION,
        "phase3_governance_gate_version": GATE_VERSION,
        "phase3_governance_advisory_only": True,
        "phase3_governance_not_for_runtime_policy": True,
        "phase3_category_readiness_row_count": len(category_readiness_by_category),
        "phase3_family_governance_row_count": len(rows),
        "phase3_generated_artifact_row_counts": {
            "phase3_category_readiness_rows": len(category_readiness_by_category),
            "phase3_family_governance_rows": len(rows),
            "phase3_candidate_leaderboard_rows": len(leaderboard_rows),
        },
        "phase3_category_readiness_rows": [category_readiness_by_category[key] for key in sorted(category_readiness_by_category)],
        "phase3_family_governance_rows": rows,
        "phase3_candidate_leaderboard_advisory_only": True,
        "phase3_candidate_leaderboard_not_for_runtime_policy": True,
        "phase3_candidate_leaderboard_row_count": len(leaderboard_rows),
        "phase3_candidate_leaderboard_candidate_count": sum(
            1 for row in leaderboard_rows if row["gate_clear"] is True
        ),
        "phase3_candidate_leaderboard_rows": leaderboard_rows,
        "phase3_advisory_allowlist_review_families": bucket("advisory_allowlist_review"),
        "phase3_advisory_kill_review_families": bucket("advisory_kill_review"),
        "phase3_advisory_suppressed_families": bucket("advisory_suppressed"),
        "phase3_advisory_watch_families": bucket("advisory_positive_watch"),
        "phase3_advisory_monitor_only_families": bucket("advisory_monitor_only"),
        "phase3_insufficient_evidence_families": bucket("insufficient_evidence"),
    }


__all__ = ["build_phase3_governance_artifacts"]
