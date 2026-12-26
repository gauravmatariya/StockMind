"""Deterministic, leakage-free demand forecasting, segmentation, and backtesting."""

from __future__ import annotations

import warnings
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

import numpy as np
from statsmodels.tsa.holtwinters import ExponentialSmoothing

from app.contracts import (
    BacktestSummary,
    ConfidenceLevel,
    DemandSegment,
    ForecastExplanation,
    ForecastPoint,
    ForecastSkuInput,
    SalesObservation,
    SkuForecastResult,
)
from app.domain.calendar import MON_TO_SAT_MASK, is_working_day
from app.domain.exceptions import UnitMismatchError
from app.domain.replenishment import _units_equivalent

MODEL_VERSION = "stockmind-ts-v1.0"
_ZERO = Decimal("0")
_QUANT_4 = Decimal("0.0001")


def _dec4(value: float | Decimal) -> Decimal:
    return Decimal(str(round(float(value), 4))).quantize(_QUANT_4, rounding=ROUND_HALF_UP)


def compute_metrics(actual: list[float], forecast: list[float]) -> dict[str, float | None]:
    """Compute MAE, WAPE (None if sum(|actual|) == 0), and signed bias = mean(forecast - actual)."""
    if len(actual) != len(forecast):
        raise ValueError(
            f"actual length ({len(actual)}) must match forecast length ({len(forecast)})."
        )
    if not actual:
        return {"mae": 0.0, "wape": None, "signed_bias": 0.0}

    a_arr = np.asarray(actual, dtype=float)
    f_arr = np.asarray(forecast, dtype=float)
    abs_err = np.abs(a_arr - f_arr)
    mae = float(np.mean(abs_err))
    denom = float(np.sum(np.abs(a_arr)))
    wape = float(np.sum(abs_err) / denom) if denom > 0.0 else None
    signed_bias = float(np.mean(f_arr - a_arr))
    return {"mae": mae, "wape": wape, "signed_bias": signed_bias}


def _date_range(start_date: date, end_date: date) -> list[date]:
    days = (end_date - start_date).days + 1
    return [start_date + timedelta(days=i) for i in range(max(0, days))]


def _detect_outliers(
    active_dates: list[date],
    y_raw: np.ndarray,
    promo_by_date: dict[date, bool],
) -> tuple[list[date], float]:
    """Identify anomalous non-promo spikes using robust MAD / IQR fences."""
    non_zero_count = int(np.sum(y_raw > 0.0))
    if len(y_raw) < 7 or non_zero_count < 5:
        return [], float(np.max(y_raw)) if len(y_raw) > 0 else 0.0

    non_promo_vals = np.array(
        [v for d, v in zip(active_dates, y_raw, strict=True) if not promo_by_date.get(d, False)],
        dtype=float,
    )
    if len(non_promo_vals) < 5:
        non_promo_vals = y_raw

    med = float(np.median(non_promo_vals))
    mad = float(np.median(np.abs(non_promo_vals - med)))
    q25, q75 = np.percentile(non_promo_vals, [25, 75])
    iqr = float(q75 - q25)

    if med == 0.0 and q75 == 0.0:
        nz = non_promo_vals[non_promo_vals > 0.0]
        if len(nz) < 4:
            return [], float(np.max(y_raw))
        med_nz = float(np.median(nz))
        q25_nz, q75_nz = np.percentile(nz, [25, 75])
        iqr_nz = float(q75_nz - q25_nz)
        fence = max(q75_nz + 3.0 * iqr_nz, 3.5 * med_nz)
    else:
        scale = max(1.4826 * mad, iqr, 1.0)
        fence = max(med + 3.0 * scale, float(q75) + 3.0 * iqr, 3.0 * med if med > 0 else 0.0)

    outliers = [
        d
        for d, val in zip(active_dates, y_raw, strict=True)
        if not promo_by_date.get(d, False) and val > fence and val > 0.0
    ]
    return outliers, fence


def _clean_series_for_fit(
    active_dates: list[date],
    y_raw: np.ndarray,
    stockout_by_date: dict[date, bool],
    outlier_dates_set: set[date],
    outlier_fence: float,
) -> np.ndarray:
    """Impute stockout-censored days and winsorize non-promo spikes for stable estimation."""
    y_clean = y_raw.copy()
    non_stockout_vals = [
        float(v)
        for d, v in zip(active_dates, y_raw, strict=True)
        if not stockout_by_date.get(d, False) and v > 0.0
    ]
    fallback_median = float(np.median(non_stockout_vals)) if non_stockout_vals else 0.0

    for idx, d in enumerate(active_dates):
        if stockout_by_date.get(d, False):
            same_wd = [
                float(y_raw[j])
                for j in range(max(0, idx - 56), idx)
                if active_dates[j].weekday() == d.weekday()
                and not stockout_by_date.get(active_dates[j], False)
            ]
            imputed = float(np.median(same_wd)) if same_wd else fallback_median
            y_clean[idx] = max(y_clean[idx], imputed)
        if d in outlier_dates_set and outlier_fence > 0.0:
            y_clean[idx] = min(y_clean[idx], outlier_fence)
    return y_clean


def _has_weekly_seasonality(y: np.ndarray) -> bool:
    if len(y) < 28 or float(np.std(y)) < 1e-6:
        return False
    y_centered = y - np.mean(y)
    denom = float(np.sum(y_centered**2))
    if denom <= 1e-9:
        return False
    lag7_cov = float(np.sum(y_centered[7:] * y_centered[:-7]))
    lag7_corr = lag7_cov / denom
    return lag7_corr >= 0.25


def _predict_last_comparable(
    train: np.ndarray,
    train_dates: list[date],
    target_dates: list[date],
) -> np.ndarray:
    if len(train) == 0:
        return np.zeros(len(target_dates), dtype=float)
    last_by_wd: dict[int, float] = {}
    for d, val in zip(train_dates, train, strict=True):
        last_by_wd[d.weekday()] = float(val)
    fallback = float(train[-1])
    return np.array(
        [max(0.0, last_by_wd.get(td.weekday(), fallback)) for td in target_dates],
        dtype=float,
    )


def _predict_seasonal_naive(
    train: np.ndarray,
    train_dates: list[date],
    target_dates: list[date],
) -> np.ndarray:
    if len(train) == 0:
        return np.zeros(len(target_dates), dtype=float)
    by_wd: dict[int, list[float]] = {}
    for d, val in zip(train_dates, train, strict=True):
        by_wd.setdefault(d.weekday(), []).append(float(val))
    fallback = float(np.mean(train[-min(7, len(train)) :]))
    out = []
    for td in target_dates:
        vals = by_wd.get(td.weekday(), [])
        if vals:
            out.append(max(0.0, float(np.mean(vals[-min(4, len(vals)) :]))))
        else:
            out.append(max(0.0, fallback))
    return np.array(out, dtype=float)


def _predict_trailing_ma(train: np.ndarray, horizon: int) -> np.ndarray:
    if len(train) == 0:
        return np.zeros(horizon, dtype=float)
    window = min(28, len(train)) if len(train) >= 28 else min(14, len(train))
    rate = max(0.0, float(np.mean(train[-max(1, window) :])))
    return np.full(horizon, rate, dtype=float)


def _predict_croston_sba(train: np.ndarray, horizon: int, alpha: float = 0.15) -> np.ndarray:
    pos_indices = np.where(train > 0.0)[0]
    if len(pos_indices) == 0:
        return np.zeros(horizon, dtype=float)
    first_idx = int(pos_indices[0])
    z_hat = float(train[first_idx])
    p_hat = float(max(1, first_idx + 1))
    q = 1
    for t in range(first_idx + 1, len(train)):
        y_t = float(train[t])
        if y_t > 0.0:
            z_hat = z_hat + alpha * (y_t - z_hat)
            p_hat = p_hat + alpha * (float(q) - p_hat)
            q = 1
        else:
            q += 1
    rate = max(0.0, (1.0 - alpha / 2.0) * (z_hat / max(1.0, p_hat)))
    return np.full(horizon, rate, dtype=float)


def _predict_tsb(
    train: np.ndarray, horizon: int, alpha: float = 0.15, beta: float = 0.10
) -> np.ndarray:
    pos_vals = train[train > 0.0]
    if len(pos_vals) == 0:
        return np.zeros(horizon, dtype=float)
    p_hat = float(np.mean(train[: min(7, len(train))] > 0.0))
    z_hat = float(pos_vals[0])
    for y_t in train:
        occ = 1.0 if y_t > 0.0 else 0.0
        p_hat = p_hat + beta * (occ - p_hat)
        if y_t > 0.0:
            z_hat = z_hat + alpha * (float(y_t) - z_hat)
    rate = max(0.0, p_hat * z_hat)
    return np.full(horizon, rate, dtype=float)


def _predict_ets_holt_winters(
    train: np.ndarray,
    train_dates: list[date],
    target_dates: list[date],
) -> np.ndarray:
    horizon = len(target_dates)
    if len(train) < 28 or float(np.std(train)) < 1e-6:
        return _predict_trailing_ma(train, horizon)

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for use_seasonal in (True, False):
            try:
                if use_seasonal:
                    model = ExponentialSmoothing(
                        train,
                        trend="add",
                        damped_trend=True,
                        seasonal="add",
                        seasonal_periods=7,
                        initialization_method="estimated",
                    )
                else:
                    model = ExponentialSmoothing(
                        train,
                        trend="add",
                        damped_trend=True,
                        seasonal=None,
                        initialization_method="estimated",
                    )
                fitted = model.fit(optimized=True, use_brute=False)
                preds = np.asarray(fitted.forecast(horizon), dtype=float)
                if np.all(np.isfinite(preds)):
                    return np.maximum(0.0, preds)
            except Exception:
                continue
    return _predict_seasonal_naive(train, train_dates, target_dates)


def _run_model(
    model_name: str,
    train: np.ndarray,
    train_dates: list[date],
    target_dates: list[date],
) -> np.ndarray:
    horizon = len(target_dates)
    if model_name == "last_comparable":
        return _predict_last_comparable(train, train_dates, target_dates)
    if model_name == "seasonal_naive":
        return _predict_seasonal_naive(train, train_dates, target_dates)
    if model_name == "trailing_ma":
        return _predict_trailing_ma(train, horizon)
    if model_name == "croston_sba":
        return _predict_croston_sba(train, horizon)
    if model_name == "tsb":
        return _predict_tsb(train, horizon)
    if model_name == "ets_holt_winters":
        return _predict_ets_holt_winters(train, train_dates, target_dates)
    raise ValueError(f"Unknown forecasting model: {model_name}")


def _simulate_replenishment_impact(
    actual: np.ndarray,
    forecast: np.ndarray,
    assumed_unit_cost_minor: int = 10000,
) -> tuple[float, int, int, int]:
    """Simulate a simple L=7, R=7 policy over backtest actuals/forecasts (clearly simulated)."""
    if len(actual) == 0:
        return 1.0, 0, 0, 0

    lead_time = 7
    review_interval = 7
    avg_rate = float(np.mean(forecast)) if len(forecast) > 0 else 0.0
    resid_std = float(np.std(actual - forecast)) if len(actual) > 1 else 0.0
    safety = max(0.0, 1.645 * np.sqrt(lead_time + review_interval) * resid_std)

    stock = max(0.0, (lead_time + 2) * avg_rate + safety)
    pending: dict[int, float] = {}
    fulfilled = 0.0
    total_demand = 0.0
    stockout_days = 0
    closing_levels: list[float] = []
    cash_minor = 0

    for t in range(len(actual)):
        if t in pending:
            stock += pending.pop(t)
        d = max(0.0, float(actual[t]))
        total_demand += d
        sold = min(stock, d)
        fulfilled += sold
        if d > stock + 1e-9:
            stockout_days += 1
        stock = max(0.0, stock - d)
        closing_levels.append(stock)

        if t % review_interval == 0:
            window_end = min(len(forecast), t + lead_time + review_interval)
            expected_h = float(np.sum(forecast[t:window_end]))
            if window_end - t < lead_time + review_interval:
                expected_h += avg_rate * ((lead_time + review_interval) - (window_end - t))
            in_transit = sum(pending.values())
            order_qty = max(0.0, expected_h + safety - stock - in_transit)
            if order_qty > 0.0:
                arrival_t = t + lead_time
                pending[arrival_t] = pending.get(arrival_t, 0.0) + order_qty
                cash_minor += int(round(order_qty * assumed_unit_cost_minor))

    fill_rate = (fulfilled / total_demand) if total_demand > 0.0 else 1.0
    avg_inv_minor = int(round(float(np.mean(closing_levels)) * assumed_unit_cost_minor))
    return round(fill_rate, 4), stockout_days, avg_inv_minor, cash_minor


def _aggregate_weekly(points: list[ForecastPoint]) -> list[ForecastPoint]:
    weekly: list[ForecastPoint] = []
    for idx in range(0, len(points), 7):
        chunk = points[idx : idx + 7]
        if not chunk:
            continue
        p50_sum = sum((pt.p50 for pt in chunk), _ZERO)
        if all(pt.p10 is not None and pt.p90 is not None for pt in chunk):
            p10_sum = sum((pt.p10 for pt in chunk if pt.p10 is not None), _ZERO)
            p90_sum = sum((pt.p90 for pt in chunk if pt.p90 is not None), _ZERO)
        else:
            p10_sum = None
            p90_sum = None
        weekly.append(
            ForecastPoint(
                target_date=chunk[0].target_date,
                p10=p10_sum,
                p50=p50_sum,
                p90=p90_sum,
            )
        )
    return weekly


def _build_future_points(
    *,
    item: ForecastSkuInput,
    cutoff_date: date,
    horizon_days: int,
    selected_model: str,
    y_clean: np.ndarray,
    active_dates: list[date],
    operates_all_days: bool,
    working_days_mask: int,
    use_india_holidays: bool,
    daily_q10_err: float | None,
    daily_q90_err: float | None,
    cum_q95_err: float | None,
) -> tuple[list[ForecastPoint], Decimal, Decimal | None]:
    calendar_targets = [cutoff_date + timedelta(days=i) for i in range(1, horizon_days + 1)]
    if not calendar_targets:
        return [], _ZERO, _ZERO if daily_q90_err is not None else None

    if item.status.lower() == "discontinued":
        points = [
            ForecastPoint(target_date=td, p10=_ZERO, p50=_ZERO, p90=_ZERO)
            for td in calendar_targets
        ]
        return points, _ZERO, _ZERO

    if operates_all_days:
        open_targets = calendar_targets
    else:
        open_targets = [
            td
            for td in calendar_targets
            if is_working_day(
                td,
                working_days_mask=working_days_mask,
                use_india_holidays=use_india_holidays,
            )
        ]

    if selected_model == "manual" and item.manual_daily_forecast is not None:
        base_open_preds = np.full(
            len(open_targets), max(0.0, float(item.manual_daily_forecast)), dtype=float
        )
    elif len(y_clean) == 0:
        base_open_preds = np.zeros(len(open_targets), dtype=float)
    else:
        base_open_preds = _run_model(selected_model, y_clean, active_dates, open_targets)

    promo_set = set(item.future_promo_dates)
    uplift_factor = 1.0 + float(item.promo_uplift_pct) / 100.0
    apply_global_uplift = len(promo_set) == 0 and item.promo_uplift_pct != _ZERO

    open_pred_by_date: dict[date, float] = {}
    for td, pred_val in zip(open_targets, base_open_preds, strict=True):
        val = max(0.0, float(pred_val))
        if td in promo_set or apply_global_uplift:
            val = max(0.0, val * uplift_factor)
        open_pred_by_date[td] = val

    points: list[ForecastPoint] = []
    p50_total = 0.0
    has_intervals = daily_q10_err is not None and daily_q90_err is not None
    for td in calendar_targets:
        if td not in open_pred_by_date:
            p50_val = 0.0
            p10_dec = _ZERO if has_intervals else None
            p90_dec = _ZERO if has_intervals else None
        else:
            p50_val = open_pred_by_date[td]
            p50_total += p50_val
            if has_intervals:
                assert daily_q10_err is not None and daily_q90_err is not None
                p10_val = max(0.0, p50_val + daily_q10_err)
                p90_val = max(p50_val, p50_val + max(0.0, daily_q90_err))
                p10_dec = _dec4(p10_val)
                p90_dec = _dec4(p90_val)
            else:
                p10_dec = None
                p90_dec = None
        points.append(
            ForecastPoint(
                target_date=td,
                p10=p10_dec,
                p50=_dec4(p50_val),
                p90=p90_dec,
            )
        )

    p50_total_dec = _dec4(p50_total)
    if cum_q95_err is not None:
        prot_quantile = _dec4(max(p50_total, p50_total + max(0.0, cum_q95_err)))
    else:
        prot_quantile = None
    return points, p50_total_dec, prot_quantile


def _run_rolling_backtests(
    *,
    demand_segment: DemandSegment,
    y_raw: np.ndarray,
    y_clean: np.ndarray,
    active_dates: list[date],
    horizon_days: int,
    random_seed: int,
) -> tuple[list[BacktestSummary], str, float | None, float | None, float | None]:
    n = len(y_clean)
    if demand_segment == DemandSegment.INTERMITTENT:
        candidates = ["croston_sba", "tsb", "trailing_ma", "seasonal_naive"]
        baseline_name = "trailing_ma"
    elif demand_segment in (DemandSegment.STEADY, DemandSegment.SEASONAL):
        candidates = ["trailing_ma", "seasonal_naive", "last_comparable"]
        if n >= 35:
            candidates.insert(0, "ets_holt_winters")
        baseline_name = "seasonal_naive"
    else:
        candidates = ["trailing_ma", "last_comparable"]
        baseline_name = "trailing_ma"

    default_model = candidates[0]
    if n < 7:
        return [], default_model, None, None, None

    eval_h = max(1, min(7, horizon_days, n // 3))
    min_train = 28 if "ets_holt_winters" in candidates and n >= 35 else max(5, n // 2)
    if n - min_train < eval_h:
        min_train = max(4, n - eval_h)
    if n - min_train < 1:
        return [], default_model, None, None, None

    origins: list[int] = []
    pos = n - eval_h
    while pos >= min_train and len(origins) < 4:
        origins.append(pos)
        pos -= eval_h
    origins.reverse()

    type_model_res = tuple[str, dict[str, float | None], list[float], list[float], list[float]]
    model_results: list[type_model_res] = []
    for model_name in candidates:
        all_actual: list[float] = []
        all_pred: list[float] = []
        cum_errors: list[float] = []
        for origin in origins:
            train_y = y_clean[:origin]
            train_dates = active_dates[:origin]
            eval_dates = active_dates[origin : origin + eval_h]
            preds = _run_model(model_name, train_y, train_dates, eval_dates)
            acts = y_raw[origin : origin + eval_h]
            all_actual.extend(float(x) for x in acts)
            all_pred.extend(float(x) for x in preds)
            cum_errors.append(float(np.sum(acts) - np.sum(preds)))
        metrics = compute_metrics(all_actual, all_pred)
        model_results.append((model_name, metrics, all_actual, all_pred, cum_errors))

    complexity_rank = {
        "trailing_ma": 0,
        "last_comparable": 1,
        "seasonal_naive": 2,
        "croston_sba": 3,
        "tsb": 4,
        "ets_holt_winters": 5,
    }

    def _score_key(entry: type_model_res) -> tuple[float, float, int]:
        m_name, met, _, _, _ = entry
        w = met["wape"]
        w_key = w if w is not None else float("inf")
        return (round(w_key, 6), round(met["mae"] or 0.0, 6), complexity_rank.get(m_name, 9))

    winner_entry = min(model_results, key=_score_key)
    winner_name = winner_entry[0]

    summaries: list[BacktestSummary] = []
    daily_q10_err: float | None = None
    daily_q90_err: float | None = None
    cum_q95_err: float | None = None

    for m_name, met, acts, preds, cum_errs in model_results:
        act_arr = np.asarray(acts, dtype=float)
        pred_arr = np.asarray(preds, dtype=float)
        residuals = act_arr - pred_arr

        if n >= 14 and len(residuals) > 0:
            q10 = float(np.quantile(residuals, 0.10))
            q90 = float(np.quantile(residuals, 0.90))
            low = np.maximum(0.0, pred_arr + q10)
            high = np.maximum(pred_arr, pred_arr + max(0.0, q90))
            coverage = float(np.mean((act_arr >= low - 1e-9) & (act_arr <= high + 1e-9)))
        else:
            q10 = None
            q90 = None
            coverage = None

        fill_rate, stockout_days, avg_inv_minor, cash_minor = _simulate_replenishment_impact(
            act_arr, pred_arr
        )
        summaries.append(
            BacktestSummary(
                model_name=m_name,
                baseline_name=baseline_name,
                horizon_days=eval_h,
                demand_segment=demand_segment,
                mae=round(float(met["mae"] or 0.0), 4),
                wape=round(float(met["wape"]), 4) if met["wape"] is not None else None,
                signed_bias=round(float(met["signed_bias"] or 0.0), 4),
                interval_coverage=round(coverage, 4) if coverage is not None else None,
                sample_size=len(acts),
                is_winner=(m_name == winner_name),
                sim_fill_rate=fill_rate,
                sim_stockout_days=stockout_days,
                sim_avg_inventory_minor=avg_inv_minor,
                sim_cash_required_minor=cash_minor,
            )
        )

        if m_name == winner_name and n >= 14 and len(residuals) > 0:
            daily_q10_err = q10
            daily_q90_err = q90
            # Calibrated protection-period quantile from cumulative window residuals
            # (never summing independent daily quantiles).
            rng = np.random.default_rng(random_seed)
            block_len = max(1, min(horizon_days, eval_h))
            if len(residuals) >= block_len:
                boot_sums = []
                for _ in range(400):
                    starts = rng.integers(0, len(residuals) - block_len + 1, size=1)
                    boot_sums.append(float(np.sum(residuals[starts[0] : starts[0] + block_len])))
                combined = np.concatenate(
                    [np.asarray(cum_errs, dtype=float), np.asarray(boot_sums, dtype=float)]
                )
                raw_q95 = float(np.quantile(combined, 0.95))
            else:
                raw_q95 = float(np.quantile(cum_errs, 0.95)) if cum_errs else 0.0
            scale_factor = float(np.sqrt(max(1, horizon_days) / float(block_len)))
            cum_q95_err = max(0.0, raw_q95 * scale_factor)

    return summaries, winner_name, daily_q10_err, daily_q90_err, cum_q95_err


def forecast_sku(
    item: ForecastSkuInput,
    cutoff_date: date,
    horizon_days: int = 30,
    granularity: str = "daily",
    working_days_mask: int = MON_TO_SAT_MASK,
    use_india_holidays: bool = True,
    random_seed: int = 42,
) -> SkuForecastResult:
    """Forecast SKU demand strictly from observations <= cutoff_date with zero target leakage."""
    if horizon_days < 0:
        raise ValueError("horizon_days must be non-negative.")
    if granularity not in ("daily", "weekly"):
        raise ValueError(f"Unsupported granularity '{granularity}'; expected 'daily' or 'weekly'.")

    # STRICT CUTOFF SLICING: ignore all observations after cutoff_date.
    valid_obs: list[SalesObservation] = [
        obs for obs in item.observations if obs.business_date <= cutoff_date
    ]

    sold_by_date: dict[date, Decimal] = {}
    promo_by_date: dict[date, bool] = {}
    stockout_by_date: dict[date, bool] = {}
    returns_excluded_units = _ZERO
    cancelled_units = _ZERO

    for obs in valid_obs:
        if not _units_equivalent(obs.unit, item.base_unit):
            raise UnitMismatchError(
                f"Observation unit '{obs.unit}' does not match product base_unit "
                f"'{item.base_unit}' for SKU {item.sku}."
            )
        status = obs.status.lower()
        if status == "returned":
            returns_excluded_units += abs(obs.quantity)
            continue
        if status == "cancelled":
            cancelled_units += abs(obs.quantity)
            continue
        if status != "sold":
            raise ValueError(f"Unsupported observation status '{obs.status}' for SKU {item.sku}.")
        if obs.quantity < _ZERO:
            returns_excluded_units += abs(obs.quantity)
            continue
        sold_by_date[obs.business_date] = sold_by_date.get(obs.business_date, _ZERO) + obs.quantity
        if obs.is_promo:
            promo_by_date[obs.business_date] = True
        if obs.stockout_censored:
            stockout_by_date[obs.business_date] = True

    if valid_obs:
        first_date = min(obs.business_date for obs in valid_obs)
        all_dates = _date_range(first_date, cutoff_date)
        masked_off_dates = [
            d
            for d in all_dates
            if not is_working_day(
                d, working_days_mask=working_days_mask, use_india_holidays=use_india_holidays
            )
        ]
        operates_all_days = any(sold_by_date.get(d, _ZERO) > _ZERO for d in masked_off_dates)
        if operates_all_days:
            active_dates = all_dates
            closed_days_excluded = 0
        else:
            active_dates = [
                d
                for d in all_dates
                if is_working_day(
                    d, working_days_mask=working_days_mask, use_india_holidays=use_india_holidays
                )
            ]
            closed_days_excluded = len(masked_off_dates)
    else:
        operates_all_days = True
        active_dates = []
        closed_days_excluded = 0

    y_raw = np.array([float(sold_by_date.get(d, _ZERO)) for d in active_dates], dtype=float)
    history_days = len(active_dates)
    non_zero_days = int(np.sum(y_raw > 0.0))
    stockout_days_flagged = sum(1 for d in active_dates if stockout_by_date.get(d, False))

    outlier_dates, outlier_fence = _detect_outliers(active_dates, y_raw, promo_by_date)
    y_clean = _clean_series_for_fit(
        active_dates=active_dates,
        y_raw=y_raw,
        stockout_by_date=stockout_by_date,
        outlier_dates_set=set(outlier_dates),
        outlier_fence=outlier_fence,
    )

    if item.status.lower() == "discontinued":
        demand_segment = DemandSegment.DISCONTINUED
    elif history_days < 7:
        demand_segment = DemandSegment.COLD_START
    else:
        adi = history_days / max(1, non_zero_days)
        zero_ratio = 1.0 - (non_zero_days / history_days)
        if adi >= 1.32 or zero_ratio >= 0.30:
            demand_segment = DemandSegment.INTERMITTENT
        elif history_days >= 28 and _has_weekly_seasonality(y_clean):
            demand_segment = DemandSegment.SEASONAL
        else:
            demand_segment = DemandSegment.STEADY

    if item.manual_daily_forecast is not None:
        confidence_level = ConfidenceLevel.MANUAL
        selected_model = "manual"
        backtest_summaries, _, daily_q10_err, daily_q90_err, cum_q95_err = _run_rolling_backtests(
            demand_segment=demand_segment,
            y_raw=y_raw,
            y_clean=y_clean,
            active_dates=active_dates,
            horizon_days=max(1, horizon_days),
            random_seed=random_seed,
        )
        if history_days < 14:
            daily_q10_err = None
            daily_q90_err = None
            cum_q95_err = None
    elif demand_segment == DemandSegment.DISCONTINUED:
        confidence_level = ConfidenceLevel.STANDARD
        selected_model = "discontinued"
        backtest_summaries = []
        daily_q10_err = 0.0
        daily_q90_err = 0.0
        cum_q95_err = 0.0
    elif history_days < 7:
        confidence_level = (
            ConfidenceLevel.INSUFFICIENT
            if history_days < 4 or non_zero_days == 0
            else ConfidenceLevel.LOW
        )
        selected_model = "trailing_ma"
        backtest_summaries = []
        daily_q10_err = None
        daily_q90_err = None
        cum_q95_err = None
    else:
        backtest_summaries, selected_model, daily_q10_err, daily_q90_err, cum_q95_err = (
            _run_rolling_backtests(
                demand_segment=demand_segment,
                y_raw=y_raw,
                y_clean=y_clean,
                active_dates=active_dates,
                horizon_days=max(1, horizon_days),
                random_seed=random_seed,
            )
        )
        if history_days < 14:
            confidence_level = ConfidenceLevel.LOW
            daily_q10_err = None
            daily_q90_err = None
            cum_q95_err = None
        else:
            confidence_level = ConfidenceLevel.STANDARD

    daily_points, protection_period_p50, protection_period_quantile = _build_future_points(
        item=item,
        cutoff_date=cutoff_date,
        horizon_days=horizon_days,
        selected_model=selected_model,
        y_clean=y_clean,
        active_dates=active_dates,
        operates_all_days=operates_all_days,
        working_days_mask=working_days_mask,
        use_india_holidays=use_india_holidays,
        daily_q10_err=daily_q10_err,
        daily_q90_err=daily_q90_err,
        cum_q95_err=cum_q95_err,
    )

    output_points = (
        _aggregate_weekly(daily_points) if granularity == "weekly" else daily_points
    )

    cal_mode = (
        "7-day active trading" if operates_all_days else "working-day mask + India holidays"
    )
    assumptions: list[str] = [
        f"Observations strictly filtered to business_date <= {cutoff_date.isoformat()}.",
        f"Calendar mode: {cal_mode}.",
    ]
    if returns_excluded_units > _ZERO or cancelled_units > _ZERO:
        assumptions.append(
            f"Excluded {returns_excluded_units} returned units and "
            f"{cancelled_units} cancelled units from gross demand."
        )
    if item.promo_uplift_pct != _ZERO:
        assumptions.append(f"Applied +{item.promo_uplift_pct}% promotional uplift adjustment.")
    if protection_period_quantile is not None:
        assumptions.append(
            "Protection-period P95 quantile calibrated from multi-day empirical residuals "
            "(not independent daily sums)."
        )

    limitations: list[str] = []
    if history_days < 14:
        limitations.append(
            f"Limited evidence ({history_days} active days < 14): "
            "P10/P90 quantile intervals hidden."
        )
    if history_days < 7 and item.manual_daily_forecast is None:
        limitations.append(
            "Cold-start SKU (<7 days history): using conservative trailing average fallback."
        )
    if stockout_days_flagged > 0:
        limitations.append(
            f"{stockout_days_flagged} stockout-censored days imputed during fitting; "
            "true unconstrained demand may be higher."
        )
    if outlier_dates:
        limitations.append(
            f"{len(outlier_dates)} non-promo outlier dates (>3 MAD/IQR) "
            "winsorized before model estimation."
        )
    if demand_segment == DemandSegment.DISCONTINUED:
        limitations.append("SKU status is discontinued; future demand pinned to 0.")

    explanation = ForecastExplanation(
        sku=item.sku,
        location_code=item.location_code,
        cutoff_date=cutoff_date,
        selected_model=selected_model,
        model_version=MODEL_VERSION,
        demand_segment=demand_segment,
        confidence_level=confidence_level,
        history_days=history_days,
        non_zero_days=non_zero_days,
        closed_days_excluded=closed_days_excluded,
        stockout_days_flagged=stockout_days_flagged,
        returns_excluded_units=returns_excluded_units,
        outlier_dates=outlier_dates,
        assumptions=assumptions,
        limitations=limitations,
        backtest_comparison=backtest_summaries,
    )

    return SkuForecastResult(
        sku=item.sku,
        location_code=item.location_code,
        cutoff_date=cutoff_date,
        horizon_days=horizon_days,
        selected_model=selected_model,
        model_version=MODEL_VERSION,
        demand_segment=demand_segment,
        confidence_level=confidence_level,
        points=output_points,
        protection_period_p50=protection_period_p50,
        protection_period_quantile=protection_period_quantile,
        explanation=explanation,
        backtest_metrics=backtest_summaries,
    )
