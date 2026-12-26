# StockMind — AI Inventory Intelligence

> **What should you reorder this week?**  
> Auditable demand forecasting, daily closing-stock ledgers, and budget-constrained purchase planning for Indian distributors, online retailers, and multi-location store operators.

![StockMind Overview](docs/screenshots/desktop_sample_overview.png)

---

## 1. Architecture Overview

StockMind runs as a single Vercel project (**Vercel Services**) uniting a static **React + TypeScript + Vite** operations console with a same-origin **FastAPI (Python 3.12)** API on Fluid Compute, backed by **Supabase** (PostgreSQL 15+ with Supavisor transaction pooling, Row-Level Security, ES256 JWKS Authentication, and Private Object Storage). No external generative AI or LLM API is used anywhere in demand forecasting, uncertainty calibration, or purchase optimization.

```mermaid
flowchart LR
    U[Browser / Mobile SPA<br/>React 19 + TypeScript + Vite] -->|Same-origin HTTPS| V[Vercel Edge & Routing]
    V -->|"/(*)"| FE[Static Frontend Service]
    V -->|"/api/v1/(*)"| BE[FastAPI Python 3.12<br/>Fluid Compute Service]
    BE -->|JWKS ES256 Verify| AUTH[Supabase Auth]
    BE -->|NullPool Port 6543<br/>Supavisor Pooler| PG[(Supabase PostgreSQL<br/>36 Tenant Tables + RLS)]
    BE -->|Signed URLs<br/>Service Role Server-Only| ST[Supabase Private Bucket<br/>stockmind-private]
    BE -->|Optional Read-Only<br/>Allowlisted GraphQL| SH[Shopify Admin API 2026-07]
    BE -->|MILP Solver| HIGHS[HiGHS / highspy +<br/>statsmodels + holidays IN]
```

### Key Design Guarantees
- **Exact Money & Units:** All currency values are stored as exact integer minor units (`*_minor`, e.g., paise for `INR` where `₹1 = 100 paise`, pence for `GBP`) paired with explicit ISO-4217 currency codes. Quantities use `Decimal` with explicit `base_unit` -> `purchase_unit` conversion factors. Mixing currencies or unmapped units raises `422` (`CURRENCY_MISMATCH` / `UNIT_MISMATCH`).
- **Timezones & Business Calendars:** Timestamps are stored in UTC (`TIMESTAMP WITH TIME ZONE`); calendar dates (`YYYY-MM-DD`) evaluate in workspace timezone (default `Asia/Kolkata`) with optional India gazetted holidays via `holidays.country_holidays("IN")` and configurable weekday masks. Order `sale_date`, `fulfilled_at`, and snapshot `as_of_at` are never conflated.
- **Zero Target Leakage:** Forecasting slices observations strictly to `business_date <= cutoff_date` before feature extraction, segment classification, outlier detection, or rolling-origin backtesting.
- **No Fake Live State:** Sample mode operates deterministically on an isolated seeded 30-SKU Indian distributor store (`/api/v1/sample/*`) with zero database mutations. Unconfigured Shopify connectors explicitly show `"Connection required"`. Google Sign-In is omitted until configured.

---

## 2. Screenshots

| Desktop — Inventory Overview | Desktop — SKU Detail & Explainability |
|---|---|
| ![Overview](docs/screenshots/desktop_sample_overview.png) | ![SKU Detail](docs/screenshots/desktop_sku_detail.png) |

| Desktop — Forecast Explanation Drawer | Mobile (360×780) — Purchase Planner |
|---|---|
| ![Explain Drawer](docs/screenshots/desktop_sku_explain_drawer.png) | ![Mobile Planner](docs/screenshots/mobile_planner_360x780.png) |

---

## 3. Quick Start & Verified Commands

### Prerequisites
- Python `3.12+`
- Node.js `22+` (`npm`)
- PostgreSQL (Supabase or local Docker via `docker-compose.yml`)

### Local Setup (Isolated Virtual Environment)
```bash
git clone https://github.com/gauravmatariya/StockMind.git
cd StockMind
cp .env.example .env.local
# Fill .env.local (or run `vercel env pull .env.local`)

# Backend environment
python -m venv .venv
# Windows: .venv\Scripts\activate  |  macOS/Linux: source .venv/bin/activate
pip install -r backend/requirements-dev.txt

# Apply database schema & Row-Level Security migrations
cd backend
alembic upgrade head
cd ..

# Frontend dependencies
cd frontend
npm ci
cd ..
```

### Single Local Start Command
- **Windows PowerShell:** `./start.ps1` (starts FastAPI `http://127.0.0.1:8000` + Vite UI `http://localhost:5173` with `/api` proxy; optional local Postgres via `docker compose up -d`).

### Verified Test, Lint & Build Commands
```bash
# Python lint
.venv/Scripts/python -m ruff check --ignore E501 backend/main.py backend/app backend/tests backend/alembic/env.py backend/alembic/versions/0002_rls_policies.py

# Full Python suite (41 tests: 22 unit golden + 3 Hypothesis property + 9 API/workflow integration + 1 second-dataset E2E + 6 security)
PYTHONPATH=backend .venv/Scripts/python -m pytest backend/tests tests/e2e/test_second_dataset_pipeline.py tests/security/test_security_checks.py -v

# Frontend strict TypeScript & Vite production build
cd frontend && npx tsc --noEmit && npm run build

# Playwright E2E, keyboard accessibility & responsive layout audit (41 viewport-route checks)
node tests/e2e/run_playwright_audit.mjs

# Public UCI Online Retail II benchmark (downloads CC BY 4.0 dataset to data/downloads/)
.venv/Scripts/python scripts/benchmark_uci_online_retail.py
```

---

## 4. Environment Variables

See [`.env.example`](.env.example) for placeholders (never commit `.env*` secrets):
- **Database:** `POSTGRES_URL` (Supavisor transaction pooler port `6543`, runtime uses `NullPool` + `prepare_threshold=None`), `POSTGRES_URL_NON_POOLING` (direct port `5432` for Alembic migrations), `TEST_DATABASE_URL` (isolated CI/pytest database).
- **Supabase Auth & Storage:** `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY` (server-only), `SUPABASE_STORAGE_BUCKET` (`stockmind-private`), `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY`.
- **Security & Connectors:** `TOKEN_ENCRYPTION_KEY` (Fernet key for OAuth tokens at rest), optional `SHOPIFY_CLIENT_ID`, `SHOPIFY_CLIENT_SECRET`, `SHOPIFY_API_VERSION` (`2026-07`), `VERCEL_SUPPORT_LARGE_FUNCTIONS=1`.

---

## 5. Replenishment & Optimization Walkthrough

1. **Net Available Stock (Day 0):**  
   $$\text{Available} = \max(0,\; \text{Physical} - \text{Reserved} - \text{Unavailable}) - \text{UnreservedBackorders}$$
   When snapshots are already net (`net_already_subtracted=true`), reservations are never subtracted twice.
2. **Protection Period & Daily Ledger ($d = 1 \dots H$):**  
   $H = L + R$ in consistent `calendar_days` or supplier `working_days`. Each day $d$, confirmed PO receipts due on $d$ arrive **before** day $d$ demand is consumed. If closing stock drops below zero before replenishment can land ($d \le L$), the SKU is flagged `expedite_or_transfer` with exact `earliest_shortfall_date`, `uncovered_units`, and `latest_feasible_order_date`. Confirmed POs due at $d > H$ are reported separately as `later_inbound` without masking near-term risk.
3. **Target, MOQ & Pack Rounding:**  
   $$\text{Target} = \sum_{d=1}^{H} \hat{y}_{d} + \text{SafetyBuffer}$$
   $$\text{RawNeed}_{\text{base}} = \max(0,\; \text{Target} - \text{Available} - \text{EligibleInbound})$$
   If $\text{RawNeed} > 0$, convert to purchase units, apply $\max(\text{RawNeed}_{\text{purchase}}, \text{MOQ})$, and round up to the next integer multiple of `pack_size`. If $\text{RawNeed} = 0$, order `0` even when `MOQ > 0`. Missing `unit_cost_minor` produces `blocked_missing_cost` and blocks plan approval.
4. **Budgeted MILP (`highspy` / HiGHS):**  
   Maximizes weighted unmet demand avoided subject to integer pack counts $p_i \in \{0, \dots, P_i\}$, semi-continuous MOQ ($p_i \cdot \text{pack} \ge \text{MOQ} \cdot z_i$), binary supplier minimum-spend & fixed landed charges ($y_s \in \{0,1\}$), and hard cash cap $\le \text{Budget}$. Falls back deterministically to `deterministic_greedy_fallback` on solver timeout without violating constraints.

---

## 6. Model Card & UCI Online Retail II Benchmark

- **Candidate Models:** Baselines (`last_comparable`, `seasonal_naive`, `trailing_ma`), intermittent demand (`croston_sba`, `tsb`), smooth/seasonal (`ets_holt_winters` via `statsmodels`), and documented `manual` override.
- **Metrics & Definitions:**
  - $\text{WAPE} = \frac{\sum |y - \hat{y}|}{\sum |y|}$ (returns `null` / `"Unavailable"` when $\sum |y| = 0$).
  - $\text{Signed Bias} = \frac{1}{n}\sum (\hat{y} - y)$ (positive = overforecasting).
  - Protection-period $P_{95}$ demand uses empirical multi-day cumulative residual quantiles (never summing independent daily quantiles). Intervals are hidden when evidence $< 14$ days (`cold_start` / `insufficient`).
- **Public Benchmark (`UCI Online Retail II`, CC BY 4.0, DOI `10.24432/C5CG6D`):**  
  Evaluated across **1,067,371** raw GBP transactions (`Customer ID` stripped immediately; `18,285` `C`-prefix cancellations & `3,452` negative returns separated). Across the top 15 multi-day merchandise SKUs (`docs/UCI_BENCHMARK_REPORT.md`):
  - **Mean Winner MAE:** `69.39` vs Baseline `74.87` units/day
  - **Mean Winner WAPE:** `79.75%` vs Baseline `85.52%`
  - **Mean P10–P90 Coverage:** `80.24%`
  - **Simulated Fill Rate (explicit synthetic `L=7, R=7, 95% service, 0.60x median GBP price COGS`):** `98.97%`

---

## 7. Portfolio Case Study — One Failure, Measurement & Fix

- **Product Decision:** Model replenishment using a day-by-day closing stock ledger (`Day 1..H`) rather than aggregate protection-period netting (`Target - Stock - Sum(Inbound)`).
- **Measured Failure:** On Golden Case 08 (`opening=30`, `demand=10/day`, `PO=50 due day 6`, `L=7`), aggregate period math sees `30 + 50 = 80` and schedules normal replenishment for day 7, silently missing **20 units of uncovered demand on days 4–5** before the inbound PO lands. Similarly, during UCI Online Retail II validation, SKU `23166` recorded `78,033` sold units paired with `74,494` `C`-prefix cancellations—treating raw invoices as demand inflated forecasts by >20×.
- **Architectural Fix & Verification:** Implemented daily closing-stock simulation flagging `expedite_or_transfer` with exact `first_unmet_day=4` and `uncovered_units=20`, plus strict cancellation/return separation in ingestion & `forecast_sku`, verified in `backend/tests/unit/test_golden_forecast_and_inventory.py` and `docs/UCI_BENCHMARK_REPORT.md`.
- **Live Infra Failure Caught During Integration:** Vercel's Supabase integration injects `?supa=base-pooler.x` into `POSTGRES_URL`, triggering `psycopg.ProgrammingError: invalid URI query parameter: "supa"`. Fixed in `sanitize_database_url` (`config.py`) and `sanitize_alembic_url` (`alembic/env.py`), verified by live Alembic migrations (`36` RLS-enabled tables) and `GET /api/v1/ready -> 200` in production.

---

## 8. API Contract Summary (`/api/v1`)

Full route & schema documentation lives in [`docs/CONTRACTS.md`](docs/CONTRACTS.md) and [`docs/API_SCHEMAS.md`](docs/API_SCHEMAS.md):
- Health & Sample: `/health`, `/ready`, `/sample/overview`, `/sample/inventory`, `/sample/inventory/{sku}/projection`, `/sample/forecast-lab`, `/sample/planner/simulate`, `/sample/export`, `/sample/suppliers`
- Identity & Tenancy: `/me`, `/me/revoke-sessions`, `/workspaces`, `/workspaces/{org_id}/members`, `/workspaces/{org_id}/invites`, `/invites/accept`
- Data & Connectors: `/imports/templates/{type}`, `/imports`, `/imports/{id}/preview`, `/imports/{id}/commit`, `/imports/{id}/rejected.csv`, `/imports/{id}/reverse`, `/integrations/shopify/*`
- Operations & Decisions: `/overview`, `/inventory`, `/inventory/{sku}/projection`, `/forecasts`, `/backtests`, `/jobs/{id}`, `/plans`, `/plans/{id}/lines/{line_id}`, `/plans/{id}/scenarios`, `/plans/{id}/submit|approve|reject|reopen`, `/exports`, `/alerts`, `/audit`

---

## 9. 60-Second Demo Walkthrough

1. Visit the live app and click **Explore sample store** (zero signup required).
2. On **Overview**, inspect the ₹4,58,433 stock value, **11 SKUs at risk**, and the Amber readiness notice (`2 SKUs missing unit_cost_minor`).
3. Click **`KM-TEA-250`** in **Needs attention** to inspect its actual vs P10/P50/P90 forecast chart, toggle **Data table**, and open **Explain forecast** to audit its rolling-origin MAE/WAPE and stockout imputations.
4. Open **Purchase Planner**, reduce the cash budget from `₹2,50,000` to `₹1,20,000` or delay `SUP-NILGIRI` by `4 days`, compare deferred items against remaining cash, and export **CSV / XLSX / PDF**.

---

## 10. Limitations, Recovery & Hosting Costs

- **Current Limitations:** Free-tier Supabase Auth default SMTP caps outgoing confirmation/reset emails at **2 emails/hour project-wide** (60s per-user cooldown); production multi-user rollouts require configuring a custom SMTP provider in Supabase Auth. Shopify OAuth shows `"Connection required"` until `SHOPIFY_CLIENT_ID` / `SHOPIFY_CLIENT_SECRET` are supplied. Long-running background jobs use chunked PostgreSQL leases with explicit manual `resume` rather than an always-on Celery daemon (Vercel Hobby caps functions at 300s and static schedules at ≥15-minute intervals).
- **Recovery Procedure:** Failed/interrupted import or forecast jobs preserve `cursor_offset` in `async_jobs` and resume idempotently via `POST /api/v1/jobs/{id}/resume`. Erroneous imports reverse cleanly via `POST /api/v1/imports/{id}/reverse` while marking affected approved plans `stale` instead of rewriting audit history.
- **Hosting Costs (Verified Current Tiers):** **$0/month** on Vercel Hobby (1M invocations, 300s maxDuration, Fluid Compute) + **$0/month** on Supabase Free Plan (`bom1` Mumbai, 500 MB Postgres, 1 GB Private Storage, 50K MAUs; pauses after 7 days of zero DB activity).
