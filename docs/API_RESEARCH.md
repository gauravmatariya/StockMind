# API, Runtime & Dataset Research — StockMind

**Last Verified:** 2026-12-26  
**Verified By:** Principal Engineer / Release Lead (live official documentation & CLI discovery)

This document records primary-source verification of every external runtime, database, auth, storage, connector, calendar, optimization, and benchmark dependency used in StockMind.

---

## 1. Hosting & Compute Platform — Vercel (Hobby Plan + Fluid Compute + Vercel Services)

- **Primary Sources:**
  - [Vercel Functions & Runtimes](https://vercel.com/docs/functions/runtimes)
  - [Vercel Python Runtime & FastAPI](https://vercel.com/docs/frameworks/backend/fastapi)
  - [Vercel Functions Limitations](https://vercel.com/docs/functions/limitations)
  - [Vercel Services (Beta)](https://vercel.com/docs/services)
  - [Vercel Schedules (Beta)](https://vercel.com/docs/schedules)
- **Chosen Architecture:** Single Vercel project (`stockmind-inventory`) using **Vercel Services** (`vercel.json` `"services"` + `"rewrites"`):
  - `frontend` service (`root: "frontend/"`, `framework: "vite"`, static React + TypeScript SPA with catch-all rewrite to `/index.html`).
  - `backend` service (`root: "backend/"`, FastAPI ASGI entrypoint `app.main:app`, Python 3.12 on Fluid Compute, mapped to `/api/(.*)`).
- **Verified Limits (Hobby Plan):**
  - Python versions supported: `3.12` (default), `3.13`, `3.14`.
  - Default and max function duration on Hobby: **300s (5 minutes)** on Fluid Compute (`800s` / `1800s` beta require Pro/Enterprise).
  - Uncompressed Python bundle limit: **500 MB** standard (up to **5 GB** via Large Functions Beta on Fluid Compute / `VERCEL_SUPPORT_LARGE_FUNCTIONS=1`).
  - Function request/response payload limit: **4.5 MB** (streamed responses bypass response cap; large file uploads must use direct signed upload URLs to private object storage).
  - WebSockets are not supported in Vercel-hosted Python FastAPI functions; polling / durable job status endpoints are used instead.
  - Hobby usage caps: 4 Active CPU-hours/mo, 360 GB-hours/mo, 1M invocations/mo, 10 GB Fast Origin Transfer/mo.
  - Scheduled tasks: Vercel Schedules on Hobby enforce a minimum 15-minute cadence and 15-minute jitter window; background jobs must not rely on in-memory threads after response return and therefore persist chunked leases/checkpoints in PostgreSQL with explicit manual run/resume endpoints.
- **Required Env Vars:** Configured on Vercel project per environment; local development via `vercel env pull` (never committed).
- **Verification Status:** `contract-tested` locally (`vercel` CLI 69.10.0 verified); `live-tested` upon Vercel preview/production deployment.

---

## 2. Database, Auth & Private Storage — Supabase (Free Plan via Vercel Marketplace)

- **Primary Sources:**
  - [Supabase Postgres Connection Pooling (Supavisor)](https://supabase.com/docs/guides/database/connecting-to-postgres)
  - [Supabase Auth JWT & Asymmetric Signing Keys (JWKS)](https://supabase.com/docs/guides/auth/jwts)
  - [Supabase Auth Rate Limits](https://supabase.com/docs/guides/auth/rate-limits)
  - [Supabase Storage Signed URLs](https://supabase.com/docs/guides/storage/uploads/presigned-urls)
  - [SQLAlchemy Serverless Pooling (`NullPool`)](https://docs.sqlalchemy.org/en/20/core/pooling.html)
- **Alternatives Evaluated:**
  - *Option A (Selected):* **Supabase** (Free Plan, `$0/month`, `bom1` Mumbai region) — coherent single provider for PostgreSQL 15+, Supabase Auth (signup, email verification, password reset, resend cooldown, session refresh), Row-Level Security (`auth.uid()`), and Private Storage signed URLs.
  - *Option B (Fallback):* **Neon Postgres** (`free_v3`, `sin1` Singapore) + **Vercel Blob Private Storage** + custom FastAPI password auth (Argon2id + signed cookies). Retained as documented fallback if Supabase 2-project Free Tier quota is exhausted.
- **Verified Limits & Constraints (Free Plan):**
  - Database: **500 MB** max storage (becomes read-only if exceeded); **500 MB RAM** shared CPU; **no automated backups** on free tier; **pauses after 7 days of zero database activity**.
  - Auth: **50,000 MAUs**; built-in development SMTP caps emails at **2 emails/hour project-wide** with a **60-second per-user cooldown** on signup confirmation / password reset / resend and **30 requests / 5 min per IP**. Production multi-user rollout requires configuring Custom SMTP (e.g., Resend) in Supabase Auth settings.
  - Storage: **1 GB** total storage; **5 GB cached + 5 GB uncached egress/month**.
  - Serverless DB Pooling: FastAPI on Vercel Functions MUST connect through Supavisor Transaction Pooler (`port 6543`, `POSTGRES_URL` / `DATABASE_URL`) using SQLAlchemy `NullPool` and disabled prepared statement caches (`prepare_threshold=None` for `psycopg` 3 / `prepared_statement_cache_size=0` for `asyncpg`). Alembic migrations MUST use direct/session URL (`POSTGRES_URL_NON_POOLING` on port `5432`).
- **Auth & Security Pattern:**
  - Frontend uses `@supabase/supabase-js` with public anon/publishable key (`VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY`).
  - Backend verifies Bearer JWTs locally via Supabase JWKS (`{SUPABASE_URL}/auth/v1/.well-known/jwks.json`, `ES256`/`RS256` via `PyJWKClient` with key caching, plus HS256 fallback only when legacy secret is configured).
  - `SUPABASE_SERVICE_ROLE_KEY` stays strictly server-side for private storage signed URLs and workspace admin checks — NEVER exposed to the browser.
  - Google OAuth is **omitted** from UI because no verified Google OAuth credentials are configured (no nonfunctional login buttons).
- **Required Env Vars:** `DATABASE_URL` / `POSTGRES_URL`, `POSTGRES_URL_NON_POOLING`, `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY`, `TOKEN_ENCRYPTION_KEY`.
- **Verification Status:** `live-provisioned` on `2026-12-26`: Supabase Free Plan project `stockmind-db` (`store_dVzLyy9xtQbygJgo`, ref `dreydfgngydczaouctfq`, region `bom1`, `$0/month`) provisioned via Vercel Marketplace and connected exclusively to `stockmind-inventory`. Verified live: Supavisor pooled (`POSTGRES_URL`) & direct (`POSTGRES_URL_NON_POOLING`) connectivity after stripping `?supa=` query param for `psycopg` 3, private storage bucket `stockmind-private` (`public=False`), Auth settings (`email=True`, `mailer_autoconfirm=False`, `google=False`), and live JWKS endpoint (`ES256` asymmetric signing key).

---

## 3. Store Connector (Optional Read-Only Adapter) — Shopify Admin GraphQL (`2026-07`)

- **Primary Sources:**
  - [Shopify Admin GraphQL API](https://shopify.dev/docs/api/admin-graphql)
  - [Shopify InventoryLevel & Locations](https://shopify.dev/docs/api/admin-graphql/latest/objects/InventoryLevel)
  - [Shopify API Rate Limits](https://shopify.dev/docs/api/usage/rate-limits)
  - [WooCommerce REST API v3](https://woocommerce.github.io/woocommerce-rest-api-docs/)
- **Comparison & Choice:**
  - *Shopify Admin GraphQL (`2026-07`)* vs *WooCommerce REST API (`/wp-json/wc/v3/`)*.
  - **Chosen:** **Shopify Admin GraphQL** because it supports granular read-only OAuth scopes (`read_products`, `read_orders`, `read_inventory`, `read_locations`), stable cursor pagination (`first`/`after` + `pageInfo`), explicit multi-location inventory breakdown (`available`, `on_hand`, `committed`, `incoming`), explicit `cancelledAt` & `Refund` / `LineItem` separation, signed webhooks (`X-Shopify-Hmac-Sha256`), and deterministic query-cost header telemetry (`extensions.cost.throttleStatus`). WooCommerce REST lacks native multi-location stock states and uses coarse Read/Write keys tied to WordPress user roles.
- **Verified Limits & Security Controls:**
  - Rate limit: Leaky bucket **2,000 points** (Standard) restoring at **100 pts/sec**; max **1,000 pts/query**; respect HTTP `429` + `Retry-After` and `extensions.cost.throttleStatus`.
  - SSRF protection: Outbound requests strictly allow validated `https://<shop>.myshopify.com` domains (reject private/loopback/link-local IPs, arbitrary redirects, non-HTTPS schemes).
  - Token protection: OAuth access tokens encrypted at rest via `cryptography.fernet.Fernet` (`TOKEN_ENCRYPTION_KEY`), minimum read scopes only, disconnect/revoke supported.
  - Fallback when no store credentials exist: UI clearly shows `"Connection required"`, primary CSV/XLSX ingestion handles all core workflows, and adapter is verified with recorded synthetic GraphQL contract tests.
- **Verification Status:** `contract-tested` (recorded GraphQL contract fixtures; `Connection required` for live merchant stores without OAuth credentials).

---

## 4. Public Benchmark Dataset — UCI Online Retail II

- **Primary Sources:**
  - [UCI ML Repository: Online Retail II (ID 502)](https://archive.ics.uci.edu/dataset/502/online+retail+ii)
  - Direct archive: `https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip`
- **License & Attribution:**
  - **CC BY 4.0** (Creative Commons Attribution 4.0 International).
  - Citation: Chen, D. (2012). *Online Retail II* [Dataset]. UCI Machine Learning Repository. DOI: `https://doi.org/10.24432/C5CG6D`.
- **Domain Semantics & Privacy Rules:**
  - Contains real UK non-store online retail transactions (2009-12-01 to 2011-12-09) in GBP (`£`), including cancellations (`Invoice` starting with `C`) and negative quantities.
  - **Critical caveat:** Transaction history alone does NOT establish stock on hand, supplier lead times, unit purchase costs, open purchase orders, or stockout-censored demand. All benchmark runs preserve original currency (`GBP`), strip/hash any `Customer ID`, isolate benchmark artifacts from tenant operational tables, and explicitly label any assumed lead time / review policy parameters as `simulated`.
- **Verification Status:** Pending live download & benchmark script execution.

---

## 5. Forecasting, Calendar & Optimization Libraries (Python)

- **Primary Sources:**
  - [HiGHS / `highspy` on PyPI](https://pypi.org/project/highspy/)
  - [Python `holidays` Library (MIT)](https://github.com/vacanza/python-holidays)
  - [`statsmodels` Exponential Smoothing](https://www.statsmodels.org/stable/generated/statsmodels.tsa.holtwinters.ExponentialSmoothing.html)
- **Chosen Stack:**
  - `numpy`, `pandas`, `statsmodels` (`ExponentialSmoothing` + pure-NumPy Croston-SBA, TSB, Seasonal Naive, Trailing MA, Last Comparable Period).
  - `highspy` (~1.5–2.0 MB wheel) directly calling HiGHS C++ MILP solver for constrained purchase optimization (integer pack counts + supplier activation + min spend + budget ceiling), paired with a deterministic greedy marginal-benefit-per-rupee fallback if solver times out or fails. Avoids bloated SciPy-only modeling boilerplate when possible while keeping total Python package well inside Vercel's 500 MB limit (and eligible for 5 GB Large Functions if needed).
  - `holidays` (MIT license) using `country_holidays("IN")` for India national/gazetted calendar awareness (`Asia/Kolkata`).
  - `openpyxl` + `reportlab` for spreadsheet import/export (with `'` formula-injection neutralization) and printable PDF purchase drafts.
- **No Mandatory Generative AI Dependency:** Zero forecasting, demand, or financial math calls any external LLM API; all predictions, intervals, and purchase numbers are 100% reproducible Python calculations.
