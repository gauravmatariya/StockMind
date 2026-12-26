# StockMind — UCI Online Retail II Public Benchmark Report

## 1. Attribution & Governance

- **Dataset:** Chen, D. (2012). *Online Retail II* [Dataset]. UCI Machine Learning Repository.
- **License & DOI:** CC BY 4.0 | DOI `10.24432/C5CG6D`
- **Source Archive:** `https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip` (`online_retail_ii.zip`, SHA-256 prefix `572e36277c2390fb`)
- **Date Span Evaluated:** `2009-12-01` to `2011-12-09` (cutoff = `2011-12-09`, UK retail calendar `use_india_holidays=False`)
- **Currency Preserved:** `GBP` (Pence minor units internally; GBP major units for reporting)
- **Privacy / PII Hygiene:** `Customer ID` column detected and **immediately stripped** during streaming ingestion (`customer_id_stripped = True`). Zero customer IDs or PII are persisted, cached, or reported.

## 2. Dataset Ingestion & Hygiene Counts

| Metric | Observed Count | Handling in StockMind Benchmark |
|---|---:|---|
| Total raw rows (both Excel sheets) | 1,067,371 | Streamed via `openpyxl` read-only mode |
| Valid sold rows (`Quantity > 0`, `Price > 0`, merchandise) | 1,036,982 | Fed as `SalesObservation(status='sold')` |
| Cancellations (`Invoice` starting with `C`) | 18,285 | Separated as `SalesObservation(status='cancelled')` (excluded from gross demand) |
| Negative quantity rows (non-`C` invoices) | 3,452 | Separated as `SalesObservation(status='returned')` (excluded from gross demand) |
| Zero/negative price rows (`Quantity > 0`, `Price <= 0`) | 2,695 | Excluded (inventory write-offs / free samples) |
| Non-merchandise stock codes (`POST`, `DOT`, `M`, `BANK CHARGES`, etc.) | 5,957 | Excluded (shipping/fee adjustments) |
| Skipped rows with missing core fields | 0 | Excluded |

## 3. Explicit Simulated Replenishment Policy Assumptions

> [!IMPORTANT]
> UCI Online Retail II provides historical invoice transactions only — it does **not** include warehouse stock snapshots, supplier purchase costs, or supplier lead times. All replenishment metrics below are **explicitly simulated** under documented synthetic policy assumptions:

- **Lead Time (`L`) & Review Interval (`R`):** `L = 7` active days, `R = 7` active days (`H = 14` days), matching `app.forecasting.engine._simulate_replenishment_impact`.
- **Service Level & Safety Stock:** `95%` normal quantile (`z = 1.645 * sqrt(14) * residual_std`).
- **Initial Stock on Hand:** Synthetic initial stock `(L + 2) * mean_forecast + safety_stock` at backtest window start.
- **Assumed Unit Cost (`GBP`):** `60%` of each SKU's observed median GBP selling price (synthetic 40% gross margin assumption, scaled from `engine.py` backtest residual simulation).

## 4. Aggregate Accuracy & Simulation Summary (Top 15 SKUs)

- **SKUs Evaluated:** 15 top merchandise SKUs by gross sold volume (filtered to `active_sold_days >= 60` and positive net sales to prevent 1-day cancelled bulk artifacts such as `23843` from distorting segment selection).
- **Mean Winner MAE:** `69.39` units/day vs Mean Baseline MAE `74.87` units/day
- **Mean Winner WAPE:** `79.75%` vs Mean Baseline WAPE `85.52%`
- **Mean P10–P90 Interval Coverage:** `80.24%`
- **Mean Simulated Fill Rate (under synthetic L=7, R=7 policy):** `98.97%`

### Segment Breakdown

| Segment | SKU Count | Mean Winner MAE | Mean Winner WAPE | Mean Baseline WAPE | Mean Coverage | Mean Sim Fill Rate |
|---|---:|---:|---:|---:|---:|---:|
| `intermittent` | 7 | 42.17 | 98.03% | 102.55% | 82.14% | 98.63% |
| `seasonal` | 3 | 148.42 | 61.71% | 66.70% | 78.57% | 98.06% |
| `steady` | 5 | 60.07 | 64.99% | 72.97% | 78.57% | 100.00% |

## 5. Per-SKU Rolling-Origin Backtest Results (StockMind `forecast_sku`)

| SKU | Description | Segment | Active Days | Sold Units | Cancelled | Returned | Winner Model | MAE | WAPE | Signed Bias | P10–P90 Cov. | Baseline (WAPE) | Sim Fill Rate | Sim Stockout Days | Sim Avg Inv (GBP) | Sim Cash Req (GBP) |
|---|---|---|---:|---:|---:|---:|---|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|
| `84077` | WORLD WAR 2 GLIDERS ASSTD DESIGNS | `intermittent` | 470 | 110,138 | 1,704 | 0 | `seasonal_naive` | 74.04 | 51.94% | +6.62 | 78.6% | `trailing_ma` (67.91%) | 100.00% | 0 | £173.99 | £471.76 |
| `85099B` | JUMBO BAG RED WHITE SPOTTY | `steady` | 589 | 98,349 | 1,217 | 1,400 | `ets_holt_winters` | 100.87 | 72.35% | +22.53 | 78.6% | `seasonal_naive` (88.70%) | 100.00% | 0 | £1,863.02 | £4,948.76 |
| `21212` | PACK OF 72 RETRO SPOT CAKE CASES | `steady` | 594 | 96,560 | 1,110 | 0 | `trailing_ma` | 41.11 | 62.87% | +16.48 | 78.6% | `seasonal_naive` (67.31%) | 100.00% | 0 | £255.13 | £606.46 |
| `85123A` | WHITE HANGING HEART T-LIGHT HOLDER | `seasonal` | 603 | 96,147 | 3,638 | 448 | `ets_holt_winters` | 85.04 | 65.06% | -10.65 | 78.6% | `seasonal_naive` (73.41%) | 99.43% | 1 | £1,899.15 | £6,373.37 |
| `22197` | POPCORN HOLDER , SMALL | `seasonal` | 563 | 89,898 | 809 | 10,220 | `seasonal_naive` | 314.77 | 63.20% | -283.16 | 78.6% | `seasonal_naive` (63.20%) | 96.19% | 2 | £1,368.98 | £5,495.50 |
| `84879` | ASSORTED COLOUR BIRD ORNAMENT | `steady` | 582 | 81,809 | 511 | 601 | `seasonal_naive` | 96.87 | 67.07% | -0.47 | 78.6% | `seasonal_naive` (67.07%) | 100.00% | 0 | £1,440.64 | £4,124.16 |
| `23166` | MEDIUM CERAMIC TOP STORAGE JAR | `intermittent` | 125 | 78,033 | 74,494 | 0 | `seasonal_naive` | 25.96 | 94.88% | -17.38 | 78.6% | `trailing_ma` (95.59%) | 90.38% | 5 | £172.39 | £442.21 |
| `17003` | BROCADE RING PURSE | `intermittent` | 301 | 71,430 | 740 | 0 | `seasonal_naive` | 40.59 | 90.20% | -13.75 | 78.6% | `trailing_ma` (93.53%) | 100.00% | 0 | £53.55 | £198.69 |
| `21977` | PACK OF 60 PINK PAISLEY CAKE CASES | `steady` | 565 | 56,794 | 219 | 0 | `ets_holt_winters` | 35.18 | 74.90% | -2.50 | 78.6% | `seasonal_naive` (84.24%) | 100.00% | 0 | £155.88 | £438.30 |
| `84991` | 60 TEATIME FAIRY CAKE CASES | `intermittent` | 559 | 54,716 | 350 | 0 | `croston_sba` | 45.77 | 109.73% | +5.68 | 82.1% | `trailing_ma` (113.88%) | 100.00% | 0 | £211.48 | £391.49 |
| `22492` | MINI PAINT SET VINTAGE | `intermittent` | 361 | 45,665 | 281 | 0 | `seasonal_naive` | 55.88 | 97.67% | +23.40 | 78.6% | `trailing_ma` (105.16%) | 100.00% | 0 | £370.83 | £682.51 |
| `15036` | ASSORTED COLOURS SILK FAN | `intermittent` | 433 | 44,365 | 929 | 1,000 | `trailing_ma` | 23.80 | 127.65% | -0.55 | 89.3% | `trailing_ma` (127.65%) | 100.00% | 0 | £107.21 | £278.81 |
| `20725` | LUNCH BAG RED SPOTTY | `steady` | 594 | 40,942 | 931 | 0 | `ets_holt_winters` | 26.33 | 47.74% | +3.63 | 78.6% | `seasonal_naive` (57.51%) | 100.00% | 0 | £497.74 | £1,537.53 |
| `84755` | COLOUR GLASS T-LIGHT HOLDER HANGIN | `intermittent` | 490 | 40,839 | 729 | 0 | `trailing_ma` | 29.18 | 114.13% | +2.71 | 89.3% | `trailing_ma` (114.13%) | 100.00% | 0 | £170.45 | £283.89 |
| `22178` | VICTORIAN GLASS HANGING T-LIGHT | `seasonal` | 560 | 40,748 | 1,010 | 0 | `last_comparable` | 45.46 | 56.86% | -17.89 | 78.6% | `seasonal_naive` (63.50%) | 98.57% | 2 | £365.95 | £1,457.89 |

## 6. Key Observations

1. **Cancellation & Return Hygiene Impact:** SKU `23166` (*MEDIUM CERAMIC TOP STORAGE JAR*) recorded 78,033 gross sold units alongside 74,494 cancelled units (`Invoice` starting with `C`), confirming why separating `C`-prefix cancellations is essential before demand modeling. Similarly, `23843` (80,995 sold on 1 day and 80,995 cancelled) was cleanly identified as a zero-net-demand 1-day anomaly.
2. **Segment Routing Across Real Wholesale Demand:** StockMind's ADI / zero-ratio and lag-7 autocorrelation classifier partitioned the top 15 active SKUs across `steady`, `seasonal`, and `intermittent` segments, routing smooth/seasonal SKUs to `ets_holt_winters` / `seasonal_naive` / `trailing_ma` / `last_comparable` and intermittent SKUs to `croston_sba` / `trailing_ma` / `seasonal_naive` via leakage-free rolling-origin tournament scoring.
3. **Honest Error Reporting:** Because B2B wholesale giftware orders exhibit high day-to-day order batchiness (spikes followed by zero-order days), SKU-level daily WAPE ranges reflect true wholesale volatility without cherry-picking or post-cutoff target leakage.
