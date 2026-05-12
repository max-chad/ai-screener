from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Iterable

from src.clients.polymarket_constraints import estimate_taker_fee_quote
from src.forecast.hybrid_model import ForecastTrainingSample, HybridModelConfig, fit_hybrid_model


_EPSILON = 1e-6


@dataclass(slots=True, frozen=True)
class ForecastFoldMetrics:
    train_size: int
    test_size: int
    baseline_brier: float
    hybrid_brier: float
    baseline_log_loss: float
    hybrid_log_loss: float
    baseline_calibration_error: float
    hybrid_calibration_error: float
    baseline_net_pnl_bps: float
    hybrid_net_pnl_bps: float
    brier_improvement: float = 0.0
    log_loss_improvement: float = 0.0
    calibration_bucket_count: int = 0


@dataclass(slots=True, frozen=True)
class ForecastEvalResult:
    folds: tuple[ForecastFoldMetrics, ...]
    mean_baseline_brier: float
    mean_hybrid_brier: float
    mean_baseline_log_loss: float
    mean_hybrid_log_loss: float
    mean_baseline_calibration_error: float
    mean_hybrid_calibration_error: float
    mean_baseline_net_pnl_bps: float
    mean_hybrid_net_pnl_bps: float
    accepted: bool
    mean_brier_improvement: float = 0.0
    mean_log_loss_improvement: float = 0.0
    calibration_bucket_count: int = 0
    rejection_reasons: tuple[str, ...] = ()


def _clamp_probability(value: float) -> float:
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        numeric = 0.5
    if not math.isfinite(numeric):
        numeric = 0.5
    return min(1.0, max(0.0, numeric))


def _mean(values: Iterable[float]) -> float:
    items = tuple(values)
    return sum(items) / len(items) if items else 0.0


def _brier_score(predictions: list[float], outcomes: list[float]) -> float:
    return _mean((prediction - outcome) ** 2 for prediction, outcome in zip(predictions, outcomes, strict=True))


def _log_loss(predictions: list[float], outcomes: list[float]) -> float:
    losses = []
    for prediction, outcome in zip(predictions, outcomes, strict=True):
        clipped = min(1.0 - _EPSILON, max(_EPSILON, prediction))
        losses.append(-(outcome * math.log(clipped) + (1.0 - outcome) * math.log(1.0 - clipped)))
    return _mean(losses)


def _calibration_error(predictions: list[float], outcomes: list[float]) -> float:
    return _mean(abs(prediction - outcome) for prediction, outcome in zip(predictions, outcomes, strict=True))


def _safe_positive_int(value: object, default: int = 1) -> int:
    try:
        numeric = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return max(1, default)
    if not math.isfinite(numeric):
        return max(1, default)
    return max(1, int(numeric))


def _non_empty_probability_bucket_count(predictions: Iterable[float], bucket_count: int) -> int:
    bucket_total = _safe_positive_int(bucket_count)
    return len({min(bucket_total - 1, max(0, int(_clamp_probability(prediction) * bucket_total))) for prediction in predictions})


def _build_current_scan_row_map(current_scan_rows: list[dict[str, object]] | None) -> dict[str, dict[str, object]]:
    rows: dict[str, dict[str, object]] = {}
    for row in current_scan_rows or []:
        market_id = str(row.get("market_id", "")).strip()
        if not market_id:
            continue
        rows.setdefault(market_id, dict(row))
    return rows


def _effective_cost_bps(
    sample: ForecastTrainingSample,
    *,
    current_scan_row_map: dict[str, dict[str, object]],
    fallback_cost_bps: float,
) -> float:
    row = current_scan_row_map.get(str(sample.feature_vector.market_id or "").strip(), {})
    fee_quote = estimate_taker_fee_quote(
        row,
        price=sample.feature_vector.market_prior,
        notional=0.0,
        fallback_fee_bps=fallback_cost_bps,
    )
    return fee_quote.fee_bps


def _simulate_hybrid_net_pnl_bps(
    samples: list[ForecastTrainingSample],
    predictions: list[float],
    cost_bps: float,
    *,
    current_scan_row_map: dict[str, dict[str, object]] | None = None,
) -> float:
    effective_row_map = current_scan_row_map or {}
    fallback_cost_bps = max(0.0, cost_bps)
    realized_pnls = []
    for sample, prediction in zip(samples, predictions, strict=True):
        prior = sample.feature_vector.market_prior
        realized = _clamp_probability(sample.realized_probability)
        effective_cost_points = _effective_cost_bps(
            sample,
            current_scan_row_map=effective_row_map,
            fallback_cost_bps=fallback_cost_bps,
        ) / 10_000.0
        edge = prediction - prior
        if abs(edge) <= effective_cost_points:
            realized_pnls.append(0.0)
            continue
        if edge > 0:
            realized_pnls.append((realized - prior - effective_cost_points) * 10_000.0)
        else:
            realized_pnls.append((prior - realized - effective_cost_points) * 10_000.0)
    return _mean(realized_pnls)


def _walk_forward_windows(total: int, min_train_size: int, n_splits: int) -> tuple[tuple[int, int], ...]:
    if total <= min_train_size:
        return ()
    splits = max(1, min(n_splits, total - min_train_size))
    remaining = total - min_train_size
    block = max(1, remaining // splits)
    windows: list[tuple[int, int]] = []
    train_end = min_train_size
    for index in range(splits):
        test_end = total if index == splits - 1 else min(total, train_end + block)
        if test_end > train_end:
            windows.append((train_end, test_end))
        train_end = test_end
        if train_end >= total:
            break
    return tuple(windows)


def evaluate_forecast_model(
    samples: list[ForecastTrainingSample],
    *,
    min_train_size: int = 6,
    n_splits: int = 3,
    cost_bps: float = 4.0,
    current_scan_rows: list[dict[str, object]] | None = None,
    model_config: HybridModelConfig | None = None,
    probability_bucket_count: int = 5,
) -> ForecastEvalResult:
    ordered = sorted(samples, key=lambda sample: sample.timestamp)
    windows = _walk_forward_windows(len(ordered), max(1, min_train_size), max(1, n_splits))
    fold_results: list[ForecastFoldMetrics] = []
    current_scan_row_map = _build_current_scan_row_map(current_scan_rows)
    all_hybrid_predictions: list[float] = []
    for train_end, test_end in windows:
        train_samples = ordered[:train_end]
        test_samples = ordered[train_end:test_end]
        if not train_samples or not test_samples:
            continue
        model = fit_hybrid_model(train_samples, config=model_config)
        outcomes = [_clamp_probability(sample.realized_probability) for sample in test_samples]
        baseline_predictions = [sample.feature_vector.market_prior for sample in test_samples]
        hybrid_predictions = [model.predict(sample.feature_vector).predicted_probability for sample in test_samples]
        all_hybrid_predictions.extend(hybrid_predictions)
        baseline_brier = _brier_score(baseline_predictions, outcomes)
        hybrid_brier = _brier_score(hybrid_predictions, outcomes)
        baseline_log_loss = _log_loss(baseline_predictions, outcomes)
        hybrid_log_loss = _log_loss(hybrid_predictions, outcomes)
        fold_results.append(
            ForecastFoldMetrics(
                train_size=len(train_samples),
                test_size=len(test_samples),
                baseline_brier=baseline_brier,
                hybrid_brier=hybrid_brier,
                brier_improvement=baseline_brier - hybrid_brier,
                baseline_log_loss=baseline_log_loss,
                hybrid_log_loss=hybrid_log_loss,
                log_loss_improvement=baseline_log_loss - hybrid_log_loss,
                baseline_calibration_error=_calibration_error(baseline_predictions, outcomes),
                hybrid_calibration_error=_calibration_error(hybrid_predictions, outcomes),
                calibration_bucket_count=_non_empty_probability_bucket_count(
                    hybrid_predictions,
                    probability_bucket_count,
                ),
                baseline_net_pnl_bps=0.0,
                hybrid_net_pnl_bps=_simulate_hybrid_net_pnl_bps(
                    test_samples,
                    hybrid_predictions,
                    max(0.0, cost_bps),
                    current_scan_row_map=current_scan_row_map,
                ),
            )
        )

    mean_baseline_brier = _mean(fold.baseline_brier for fold in fold_results)
    mean_hybrid_brier = _mean(fold.hybrid_brier for fold in fold_results)
    mean_brier_improvement = _mean(fold.brier_improvement for fold in fold_results)
    mean_baseline_log_loss = _mean(fold.baseline_log_loss for fold in fold_results)
    mean_hybrid_log_loss = _mean(fold.hybrid_log_loss for fold in fold_results)
    mean_log_loss_improvement = _mean(fold.log_loss_improvement for fold in fold_results)
    mean_baseline_calibration_error = _mean(fold.baseline_calibration_error for fold in fold_results)
    mean_hybrid_calibration_error = _mean(fold.hybrid_calibration_error for fold in fold_results)
    mean_baseline_net_pnl_bps = _mean(fold.baseline_net_pnl_bps for fold in fold_results)
    mean_hybrid_net_pnl_bps = _mean(fold.hybrid_net_pnl_bps for fold in fold_results)
    accepted = bool(fold_results) and (
        mean_brier_improvement > 0.0
        and mean_log_loss_improvement > 0.0
        and mean_hybrid_net_pnl_bps > mean_baseline_net_pnl_bps
    )
    rejection_reasons: list[str] = []
    if not fold_results:
        rejection_reasons.append("no_oos_folds")
    else:
        if mean_brier_improvement <= 0.0:
            rejection_reasons.append("non_positive_brier_improvement")
        if mean_log_loss_improvement <= 0.0:
            rejection_reasons.append("non_positive_log_loss_improvement")
        if mean_hybrid_net_pnl_bps <= mean_baseline_net_pnl_bps:
            rejection_reasons.append("non_positive_net_pnl_delta")
    return ForecastEvalResult(
        folds=tuple(fold_results),
        mean_baseline_brier=mean_baseline_brier,
        mean_hybrid_brier=mean_hybrid_brier,
        mean_brier_improvement=mean_brier_improvement,
        mean_baseline_log_loss=mean_baseline_log_loss,
        mean_hybrid_log_loss=mean_hybrid_log_loss,
        mean_log_loss_improvement=mean_log_loss_improvement,
        mean_baseline_calibration_error=mean_baseline_calibration_error,
        mean_hybrid_calibration_error=mean_hybrid_calibration_error,
        mean_baseline_net_pnl_bps=mean_baseline_net_pnl_bps,
        mean_hybrid_net_pnl_bps=mean_hybrid_net_pnl_bps,
        calibration_bucket_count=_non_empty_probability_bucket_count(all_hybrid_predictions, probability_bucket_count),
        accepted=accepted,
        rejection_reasons=() if accepted else tuple(rejection_reasons),
    )
