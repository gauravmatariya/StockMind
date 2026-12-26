# StockMind — Independent QA, Benchmark, Security & E2E Verification Report

**Date:** 2026-12-26  
**Scope:** Independent QA across backend contracts, UCI Online Retail II public benchmark, second independent Indian distributor dataset, security & tenant isolation controls, and Playwright E2E + responsive visual verification.

---

## Executive Summary

| Verification Suite | Outcome | Observed Counts / Key Metrics | Artifact / Test Path |
|---|---|---|---|
| Backend Unit, Property & Integration Suite | **PASSED** (`34/34`) | `22` golden unit tests, `3` Hypothesis property tests, `9` API/workflow integration tests | [backend/tests/](file:///C:/Users/gaura/Desktop/stockAi/backend/tests) |
| UCI Online Retail II Benchmark | **PASSED** (`15/15` SKUs) | `1,067,371` raw rows streamed; `Customer ID` stripped; Mean Winner MAE `69.39` vs Baseline `74.87`; Mean WAPE `79.75%` vs `85.52%`; Coverage `80.24%`; Sim Fill Rate `98.97%` | [docs/UCI_BENCHMARK_REPORT.md](file:///C:/Users/gaura/Desktop/stockAi/docs/UCI_BENCHMARK_REPORT.md) |
| Second Independent Dataset E2E Pipeline | **PASSED** (`1/1`) | `8` SKUs, `2` locations (`DEL-WH1`, `PNQ-WH2`), leading-zero `'00412'`, Indian commas `'1,25,000.50'`, `DMY` `04/07/2026`, returns/partial POs, `422 MISSING_PURCHASE_COST` block -> remediation -> approve -> CSV/XLSX/PDF export | [tests/e2e/test_second_dataset_pipeline.py](file:///C:/Users/gaura/Desktop/stockAi/tests/e2e/test_second_dataset_pipeline.py) |
| Security & Contract Verification Suite | **PASSED** (`6/6`) | Zero secrets in `frontend/dist/`, `=CMD` formula neutralization, SSRF host/IP rejections, `403 FORBIDDEN_EXPORT` viewer denial, `403 TENANT_ACCESS_DENIED` cross-tenant isolation, log redaction | [tests/security/test_security_checks.py](file:///C:/Users/gaura/Desktop/stockAi/tests/security/test_security_checks.py) |
| Playwright E2E Functional & Network Audit | **PASSED** (0 errors / 0 5xx) | `0` console errors, `0` page errors, `0` HTTP 5xx, `0` unexpected 4xx; Sample Store journey + chart/drawer/CSV export + 12 Tab focus steps verified | [tests/e2e/run_playwright_audit.mjs](file:///C:/Users/gaura/Desktop/stockAi/tests/e2e/run_playwright_audit.mjs) |
| Playwright Responsive & Visual Inspection | **PASSED** (`41/41` after fixes) | `41/41` viewport-route checks passed (`0px` max horizontal overflow across `1440x900`, `1366x768`, `768x1024`, `390x844`, `360x780`); `3` initial defects fixed and re-verified | [tests/e2e/playwright_audit_report.json](file:///C:/Users/gaura/Desktop/stockAi/tests/e2e/playwright_audit_report.json) |

Combined pytest execution across all Python suites (post-fix rerun):
```text
pytest backend/tests tests/e2e/test_second_dataset_pipeline.py tests/security/test_security_checks.py -v
-> 41 passed, 1 warning in 42.68s
```

---

## 1. UCI Online Retail II Public Benchmark

- **Script:** [scripts/benchmark_uci_online_retail.py](file:///C:/Users/gaura/Desktop/stockAi/scripts/benchmark_uci_online_retail.py)
- **Full Report:** [docs/UCI_BENCHMARK_REPORT.md](file:///C:/Users/gaura/Desktop/stockAi/docs/UCI_BENCHMARK_REPORT.md)
- **Attribution:** Chen, D. (2012), *Online Retail II*, UCI Machine Learning Repository, CC BY 4.0, DOI `10.24432/C5CG6D` (downloaded into gitignored `data/downloads/online_retail_ii.zip`).
- **Privacy & Hygiene:**
  - `Customer ID` detected and immediately stripped (`customer_id_stripped = True`); zero PII retained or output.
  - `1,067,371` raw rows across `Year 2009-2010` and `Year 2010-2011`: `1,036,982` valid sold rows, `18,285` `C`-prefix cancellations separated, `3,452` non-`C` negative-quantity rows separated as returns, `2,695` zero/negative price rows excluded, `5,957` non-merchandise rows (`POST`, `DOT`, `M`, `BANK CHARGES`, etc.) excluded.
  - `GBP` currency preserved (`pence` minor units).
- **Rolling-Origin Backtest Findings (Top 15 multi-day merchandise SKUs across `steady`, `seasonal`, `intermittent`):**
  - **Mean Winner MAE:** `69.39` vs Baseline `74.87`
  - **Mean Winner WAPE:** `79.75%` vs Baseline `85.52%`
  - **Mean P10–P90 Coverage:** `80.24%`
  - **Simulated Replenishment (explicit synthetic `L=7d`, `R=7d`, `95%` safety stock, `0.60x` median GBP price COGS assumption):** `98.97%` mean fill rate across `15` SKUs.

---

## 2. Second Independent Dataset Verification

- **Generator:** [scripts/generate_second_dataset.py](file:///C:/Users/gaura/Desktop/stockAi/scripts/generate_second_dataset.py)
- **Fixtures (`fixtures/second_dataset/`):**
  - [products_suppliers.xlsx](file:///C:/Users/gaura/Desktop/stockAi/fixtures/second_dataset/products_suppliers.xlsx) (`8` electrical/hardware SKUs, `'00412'` formatted as explicit text `@`, `ELEC-SURGE-6A` missing `unit_cost_minor`)
  - [sales_history.csv](file:///C:/Users/gaura/Desktop/stockAi/fixtures/second_dataset/sales_history.csv) (`DEL-WH1` & `PNQ-WH2`, `DMY` dates ending `04/07/2026`, `'1,25,000.50'` bulk unit price, `4` returns, `2` cancellations)
  - [stock_snapshot.csv](file:///C:/Users/gaura/Desktop/stockAi/fixtures/second_dataset/stock_snapshot.csv) (`16` rows at `04/07/2026`, `'1,25,000.50'` on-hand quantity for `ELEC-CONDUIT-25 @ PNQ-WH2`)
  - [open_pos.csv](file:///C:/Users/gaura/Desktop/stockAi/fixtures/second_dataset/open_pos.csv) (partial POs `PO-BHE-2026-01` = `50` net eligible, `PO-BHE-2026-02` = `40` net eligible, later PO `PO-BHE-2026-03` = `60` `later_inbound`, unconfirmed `PO-BHE-2026-04` excluded)
- **E2E Pipeline Test (`tests/e2e/test_second_dataset_pipeline.py`):**
  - Verified isolated `TEST_DATABASE_URL` SQLite execution: ambiguous date confirmation (`422 AMBIGUOUS_DATE_FORMAT` -> `DMY` -> `sale_date == 2026-07-04`, zero `2026-04-07`), leading zero `'00412'` preservation, Indian comma parsing (`12500050` minor & `Decimal('125000.5000')`), `16 * 30 = 480` forecast rows, `blocked_missing_cost` line detection, `422 MISSING_PURCHASE_COST` approval block, cost remediation -> plan approval -> CSV/XLSX/PDF export downloads.

---

## 3. Security & Contract Verification

All 6 tests in [tests/security/test_security_checks.py](file:///C:/Users/gaura/Desktop/stockAi/tests/security/test_security_checks.py) passed:
1. **`frontend/dist/` & `frontend/src/` secret scan:** Zero matches for `SERVICE_ROLE`, `SUPABASE_SERVICE_ROLE_KEY`, `SUPABASE_JWT_SECRET`, `TOKEN_ENCRYPTION_KEY`, `SHOPIFY_CLIENT_SECRET`, `DATABASE_URL`, `POSTGRES_URL`, `POSTGRES_PASSWORD`, `postgres://`, `postgresql://`, `shpat_`, or any `.env.local` secret value. Confirmed the only `POSTGRES_` identifier in `frontend/dist/assets/vendor-supabase-*.js` is the `@supabase/supabase-js` Realtime enum `POSTGRES_CHANGES`.
2. **Formula injection neutralization:** Verified `=CMD`, `+cmd`, `@SUM`, `-1+1`, `\t=` are rejected at import (`UNSAFE_SPREADSHEET_FORMULA`) and neutralized with leading `'` in `rejected.csv` as well as CSV & XLSX plan exports while keeping XLSX numeric columns strictly numeric (`int`/`float`).
3. **Shopify SSRF rejections:** Verified `422 VALIDATION_ERROR` for `127.0.0.1`, `169.254.169.254`, `10.0.0.1`, `[::1]`, `localhost`, `http://...`, `evil.com`, subdomain suffix spoofing (`*.myshopify.com.evil.com`), ports (`:8080`), `@` credentials, and path/query injection both in `validate_shopify_domain` and `POST /api/v1/integrations/shopify/connect`.
4. **Viewer export denial & RBAC:** Verified `403 FORBIDDEN_EXPORT` for viewers (`can_export=False`) on plan/inventory exports and downloads, planner denial when `planner_can_export=False`, and `403 FORBIDDEN_ROLE` on unauthorized mutations.
5. **Cross-tenant isolation:** Verified `403 TENANT_ACCESS_DENIED` on cross-tenant `X-Workspace-Id` headers and IDOR attempts across plans, exports, imports, integrations, and workspace updates.
6. **Secret redaction & error envelopes:** Verified `redact_secrets` masks Bearer tokens, Postgres DSN passwords, Shopify tokens, and service role keys; unauthenticated endpoints return `401` with `X-Request-Id` and zero traceback exposure.

---

## 4. Playwright E2E, Keyboard Accessibility & Visual Responsive Verification

- **Runner:** [tests/e2e/run_playwright_audit.mjs](file:///C:/Users/gaura/Desktop/stockAi/tests/e2e/run_playwright_audit.mjs) (Chromium `1234`, local FastAPI uvicorn `127.0.0.1:8000` with isolated `TEST_DATABASE_URL`, Vite `127.0.0.1:5173`).
- **Runtime Hygiene:** `0` console errors, `0` uncaught page errors, `0` HTTP 5xx, `0` unexpected 4xx across the entire walkthrough and all `41` viewport-route checks.
- **Functional E2E Coverage:**
  - Walked `/`, `/sample/overview`, `/sample/inventory`, `/sample/inventory/KM-TEA-250` (SVG chart bounding box verified, `"Data table"` / `"Chart view"` toggle verified, `"Explain forecast"` drawer + rolling backtest table verified), `/sample/forecast-lab`, `/sample/planner` (pinned baseline, changed budget `250000 -> 120000`, selected delayed supplier + `delay = 4`, verified funded spend reacted and CSV export downloaded cleanly), `/sample/suppliers`, `/auth`, `/auth/recovery`.
  - Keyboard `Tab` navigation sampled `12` sequential focusable controls cleanly; `Escape` closed the Explain drawer.
- **Viewport Overflow Results (`scrollWidth <= innerWidth` — Post-Fix Re-Verification):**
  - `1440x900` (9 routes): **9/9 passed** (`0px` overflow)
  - `1366x768` (8 routes): **8/8 passed** (`0px` overflow)
  - `768x1024` (8 routes): **8/8 passed** (`0px` overflow)
  - `390x844` (8 routes): **8/8 passed** (`0px` overflow)
  - `360x780` (8 routes): **8/8 passed** (`0px` overflow)
- **Saved Screenshots (`docs/screenshots/`):**
  - [desktop_sample_overview.png](file:///C:/Users/gaura/Desktop/stockAi/docs/screenshots/desktop_sample_overview.png)
  - [desktop_sku_detail.png](file:///C:/Users/gaura/Desktop/stockAi/docs/screenshots/desktop_sku_detail.png)
  - [desktop_sku_explain_drawer.png](file:///C:/Users/gaura/Desktop/stockAi/docs/screenshots/desktop_sku_explain_drawer.png)
  - [desktop_planner.png](file:///C:/Users/gaura/Desktop/stockAi/docs/screenshots/desktop_planner.png)
  - [mobile_overview_390x844.png](file:///C:/Users/gaura/Desktop/stockAi/docs/screenshots/mobile_overview_390x844.png)
  - [mobile_planner_360x780.png](file:///C:/Users/gaura/Desktop/stockAi/docs/screenshots/mobile_planner_360x780.png)

---

## 5. Defects Identified & Fixed (Verified in Re-Run)

Three real reproducible defects were identified by QA, fixed by Lead, and re-verified as **RESOLVED** (`41/41` pytest passed, `41/41` Playwright viewport checks passed with `0px` overflow):

1. **Defect #1 — Mobile Horizontal Overflow & Clipped Header CTA on `/` (`390x844` & `360x780`):**
   - **Location:** `frontend/src/pages/HomePage.tsx` (lines 47–76)
   - **Resolution:** Hid redundant header `"Sample Store"` text link below `sm` (hero retains primary `"Explore sample store"` CTA) and tightened header spacing -> **0px overflow verified**.

2. **Defect #2 — Mobile Horizontal Overflow & Clipped Action Bar on `/sample/planner` (`390x844` & `360x780`):**
   - **Location:** `frontend/src/components/ui/Card.tsx` (line 45 `CardHeader` `actions`) & `frontend/src/pages/PlannerPage.tsx`
   - **Resolution:** Replaced `shrink-0` on `CardHeader` `actions` with `flex-wrap max-w-full min-w-0` -> **0px overflow verified**.

3. **Defect #3 — Contradictory Data Readiness Badge in Sample Overview (`backend/app/domain/sample_store.py`):**
   - **Location:** `backend/app/domain/sample_store.py` (line 1365)
   - **Resolution:** Computed `"can_approve_purchase_plan": skus_missing_cost == 0` -> **verified `"Action required before approval"` badge renders consistently**.
