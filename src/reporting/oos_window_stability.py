from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
import math
from typing import Any

from src.validation.shadow_pnl import ShadowTradeObservation

_MARKOUT_FIELD_BY_HORIZON = {
    "5m": "markout_5m_bps",
    "15m": "markout_15m_bps",
    "30m": "markout_30m_bps",
    "1h": "markout_1h_bps",
    "2h": "markout_2h_bps",
    "4h": "markout_4h_bps",
    "24h": "markout_24h_bps",
}


def _finite_float(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _text(value: object) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _rounded(value: float | None, digits: int = 6) -> float | None:
    if value is None or not math.isfinite(value):
        return None
    return round(value, digits)


def _mean(values: Iterable[float]) -> float | None:
    material = [value for value in values if math.isfinite(value)]
    if not material:
        return None
    return sum(material) / len(material)


def _markout_status(row: ShadowTradeObservation, horizon: str) -> str:
    raw_status = row.markout_status_by_horizon
    if isinstance(raw_status, Mapping):
        return _text(raw_status.get(horizon)).lower()
    try:
        return _text(dict(raw_status).get(horizon)).lower()
    except (TypeError, ValueError):
        return ""


def _observation_value(row: ShadowTradeObservation, horizon: str) -> float | None:
    if horizon == "resolution":
        return _finite_float(row.net_resolution_pnl)
    field = _MARKOUT_FIELD_BY_HORIZON.get(horizon)
    if field is None:
        return None
    return _finite_float(getattr(row, field, None))


def _window_id(row: ShadowTradeObservation) -> str:
    if row.cycle_id >= 0:
        return f"cycle:{row.cycle_id}"
    entry_ts = _finite_float(row.entry_ts)
    if entry_ts is not None and entry_ts >= 0:
        return f"entry_ts:{int(entry_ts)}"
    return "unknown"


def _window_sort_key(window: str) -> tuple[int, float | str]:
    prefix, separator, suffix = window.partition(":")
    if separator and prefix in {"cycle", "entry_ts"}:
        number = _finite_float(suffix)
        if number is not None:
            return (0 if prefix == "cycle" else 1, number)
    return (2, window)


def _classify_window_series(
    window_values: list[float],
    *,
    min_material_windows: int,
    min_positive_mean_bps: float,
    decay_tolerance_bps: float,
) -> tuple[str, tuple[str, ...]]:
    blockers: list[str] = []
    if len(window_values) < min_material_windows:
        blockers.append("insufficient_material_windows")
    if len(window_values) < 2:
        blockers.append("insufficient_repeated_windows")
    if blockers:
        return "insufficient_window_evidence", tuple(blockers)
    if any(value <= min_positive_mean_bps for value in window_values):
        blockers.append("non_positive_window_mean")
    if any(later < earlier - decay_tolerance_bps for earlier, later in zip(window_values, window_values[1:], strict=False)):
        blockers.append("decaying_window_sequence")
    if blockers:
        return "negative_or_decaying", tuple(blockers)
    return "stable_positive", ()


def build_oos_window_stability_artifact(
    observations: list[ShadowTradeObservation],
    *,
    horizons: tuple[str, ...] = ("5m", "30m", "2h", "resolution"),
    min_material_windows: int = 3,
    min_positive_mean_bps: float = 0.0,
    decay_tolerance_bps: float = 0.0,
) -> dict[str, Any]:
    """Build advisory-only OOS/window stability diagnostics.

    Missing markout/resolution windows are counted as missing/pending and never
    converted to zero. Stable-positive requires repeated material windows for the
    same family/horizon and no negative/decaying sequence.
    """
    min_windows = max(2, int(min_material_windows))
    grouped: dict[tuple[str, str], dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    missing_counts: Counter[tuple[str, str]] = Counter()
    pending_counts: Counter[tuple[str, str]] = Counter()
    observed_segments: set[str] = set()
    for row in observations:
        segment = row.family.strip() or "unknown"
        observed_segments.add(segment)
        window = _window_id(row)
        for horizon in horizons:
            value = _observation_value(row, horizon)
            key = (segment, horizon)
            if value is not None:
                grouped[key][window].append(value)
                continue
            status = _markout_status(row, horizon)
            if horizon == "resolution":
                status = row.resolution_status.strip().lower()
            if status in {"pending", "unavailable", "missing", "", "unknown"}:
                pending_counts[key] += 1
            else:
                missing_counts[key] += 1
    rows: list[dict[str, Any]] = []
    label_counts: Counter[str] = Counter()
    blocker_counts: Counter[str] = Counter()
    stable_positive_count = 0
    keys = set(grouped) | set(pending_counts) | set(missing_counts)
    for segment in observed_segments:
        for horizon in horizons:
            keys.add((segment, horizon))
    for segment, horizon in sorted(keys):
        window_means = []
        for window, values in sorted(grouped.get((segment, horizon), {}).items(), key=lambda item: _window_sort_key(item[0])):
            mean_value = _mean(values)
            if mean_value is not None:
                window_means.append((window, mean_value))
        values = [value for _, value in window_means]
        label, blockers = _classify_window_series(
            values,
            min_material_windows=min_windows,
            min_positive_mean_bps=min_positive_mean_bps,
            decay_tolerance_bps=max(0.0, decay_tolerance_bps),
        )
        if pending_counts[(segment, horizon)] and label == "stable_positive":
            label = "insufficient_window_evidence"
            blockers = ("pending_or_missing_windows",)
        label_counts[label] += 1
        for blocker in blockers:
            blocker_counts[blocker] += 1
        if label == "stable_positive":
            stable_positive_count += 1
        rows.append(
            {
                "segment": segment,
                "horizon": horizon,
                "stability_label": label,
                "material_window_count": len(values),
                "required_material_window_count": min_windows,
                "window_mean_values": [_rounded(value) for value in values],
                "first_window_mean": _rounded(values[0] if values else None),
                "last_window_mean": _rounded(values[-1] if values else None),
                "mean_window_value": _rounded(_mean(values)),
                "pending_or_missing_window_count": pending_counts[(segment, horizon)],
                "invalid_window_count": missing_counts[(segment, horizon)],
                "blockers": list(blockers),
                "advisory_only": True,
                "not_for_runtime_policy": True,
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
            }
        )
    return {
        "schema_version": "oos_window_stability_v1",
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "segment_horizon_count": len(rows),
        "stable_positive_count": stable_positive_count,
        "label_counts": dict(sorted(label_counts.items())),
        "blocker_counts": dict(sorted(blocker_counts.items())),
        "rows": rows,
    }
