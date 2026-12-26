# StockMind | Shared Engineering Contracts & Architecture

All backend, forecasting/optimization, frontend, and QA engineers MUST conform strictly to these contracts.

---

## 1. Money, Quantities, Timezones & Naming

- **Money:** Integer minor units (`*_minor: int`, e.g., paise for `INR` where `₹1 = 100 paise`, pence for `GBP`), paired with ISO-4217 `currency: str` (`"INR"` default). Never float-round money in calculations; use `Decimal` / exact integers and only format for presentation (`en-IN` grouping for `INR`).
- **Quantities:** `Decimal` serialized in JSON as numeric/string preserving precision up to 4 decimal places; integer pack counts (`packs: int`) for purchase recommendations.
- **Units:** Every product has `base_unit` (`unit`, `kg`, `litre`, `box`, etc.) and each supplier-product link specifies `purchase_unit` and `unit_conversion_factor` (`1 purchase_unit = factor * base_unit`). Mixing unmapped incompatible units raises `422 UNIT_MISMATCH`.
- **Currencies:** Each workspace and planning run operates in one currency. Mixing currencies silently raises `422 CURRENCY_MISMATCH`.
- **Timestamps & Dates:** Persist timestamps in UTC ISO-8601. Calendar dates (`YYYY-MM-DD`) resolve in workspace `timezone` (default `"Asia/Kolkata"`). Keep `sale_date` (order business date), `fulfilled_at` (dispatch), and `as_of_at` (stock snapshot) distinct.

---

## 2. Error Envelope & Headers

Every response includes `X-Request-Id`. Every error returns:

```json
{
  "error": {
    "code": "CONFLICT_VERSION_MISMATCH",
    "message": "Plan version 2 is stale; latest version is 3.",
    "request_id": "req_01J...",
    "details": {}
  }
}
```

Standard error codes:
- `401 UNAUTHORIZED` / `SESSION_EXPIRED` / `TOKEN_REVOKED`
- `403 FORBIDDEN_ROLE` / `FORBIDDEN_EXPORT` / `TENANT_ACCESS_DENIED`
- `404 NOT_FOUND`
- `409 CONFLICT_VERSION_MISMATCH` / `CONFLICT_IDEMPOTENCY` / `STALE_APPROVAL_REQUIRED`
- `422 VALIDATION_ERROR` / `CURRENCY_MISMATCH` / `UNIT_MISMATCH` / `MISSING_PURCHASE_COST` / `AMBIGUOUS_DATE_FORMAT` / `UNSAFE_SPREADSHEET_FORMULA`
- `429 RATE_LIMITED` (includes `Retry-After`)

---

## 3. Role Matrix

| Capability | `owner` | `planner` | `approver` | `viewer` |
|---|---:|---:|---:|---:|
| Read workspace & drilldowns | Yes | Yes | Yes | Yes |
| Edit workspace settings / retention / members / invites | Yes | No | No | No |
| Manage connectors (Shopify OAuth / sync / disconnect) | Yes | No | No | No |
| Create/preview/commit/reverse CSV/XLSX imports | Yes | Yes | No | No |
| Run forecasts, backtests & planning scenarios | Yes | Yes | No | No |
| Edit draft plan line override (requires `reason`) | Yes | Yes | No | No |
| Submit plan for approval | Yes | Yes | No | No |
| Approve / reject / reopen submitted plan | Yes* | No | Yes* | No |
| Export CSV / XLSX / PDF | Yes | Yes** | Yes | No*** |

\* When `two_person_review=true`, the actor who created/submitted the plan version CANNOT approve it (`403 TWO_PERSON_REVIEW_REQUIRED`). When `two_person_review=false` and `allow_solo_owner_approval=true`, a solo owner may approve their own draft; audit log records `policy_rule`.  
\*\* `planner` can export unless workspace restricts exports.  
\*\*\* `viewer` is denied exports (`403 FORBIDDEN_EXPORT`) unless `membership.can_export=true`.

---

## 4. Replenishment & Optimization Semantics

1. **Snapshot Day 0 (`as_of_at`):**
   `available_stock = max(0, physical_on_hand - reserved_units - unavailable_units) - unreserved_backorders` (or tracked cleanly so net_already_subtracted is never double-subtracted; negative projected stock represents uncovered backorders/shortfall).
2. **Protection Period (`H`):**
   `H = lead_time_days (L) + review_interval_days (R)`. Evaluated consistently in calendar days or supplier working days (`calendar_type`), never mixed.
3. **Daily Closing Stock Ledger (`d = 1..H`):**
   On each day `d`: receipts scheduled for day `d` arrive **before** day `d` demand is consumed.
   - `eligible_inbound` = sum of confirmed PO outstanding units (`max(0, ordered - received - cancelled - already_in_stock)`) arriving on days `1..H`.
   - `later_inbound` = confirmed outstanding units arriving on day `> H` (shown separately, never reduces day `1..H` raw need).
   - If closing stock on any day `d <= H` drops `< 0` (under lost-sales or backorder convention), flag `expedite_or_transfer=True`, record `earliest_shortfall_date`, total `uncovered_units` before replenishment can land (`d <= L`), and `latest_feasible_order_date`.
4. **Target & Raw Need:**
   - `target_stock = expected_demand_over_H + safety_stock` (where `safety_stock` is explicit `safety_stock_units` OR calibrated protection-period cumulative demand quantile `Q(service_target) - mean_H`, never added twice).
   - `raw_need = max(0, target_stock - available_stock + unreserved_backorders_adjustment - eligible_inbound)` (in consistent base units, converted to purchase units).
   - If `raw_need == 0`: `unconstrained_order_qty = 0`.
   - If `raw_need > 0`: `qty_after_moq = max(raw_need, moq_units)`, rounded UP to next integer multiple of `pack_size_units`: `ceil(qty_after_moq / pack_size) * pack_size`.
   - Missing `unit_cost_minor` blocks budgeted recommendation (`status_flag = "blocked_missing_cost"`).
5. **Constrained Budget Optimization (HiGHS MILP + Deterministic Fallback):**
   - Decision variables per eligible line `i`: integer packs `p_i >= 0` (up to unconstrained packs `P_i`), binary supplier activation `y_s in {0, 1}` if `min_order_value_minor > 0` or `landed_charge_minor > 0`.
   - Hard constraints:
     - `sum_i (p_i * pack_size_i * unit_cost_i) + sum_s (y_s * landed_charge_s) <= budget_minor`
     - `if p_i > 0: p_i * pack_size_i >= moq_i` (semi-continuous via binary `z_i`)
     - `if y_s == 1: sum_{i in s} line_cost_i >= supplier_min_order_value_minor`
   - Objective: maximize expected unmet demand avoided weighted by `priority_score` (and margin/risk weight), with small tie-breaker favoring earlier risk & fewer deferred lines.
   - If HiGHS fails or exceeds `solver_timeout_ms`, run deterministic greedy marginal-benefit-per-rupee packing fallback, verify all hard constraints, and set `solver_used = "deterministic_greedy_fallback"`.

---

## 5. Forecasting & Backtesting Semantics

- **WAPE:** `sum(|actual - forecast|) / sum(|actual|)`. If `sum(|actual|) == 0`, return `wape = null` and report `mae`.
- **Signed Mean Error (Bias):** `mean(forecast - actual)` so **positive bias = overforecasting**.
- **No Target Leakage:** Features for cutoff `T` ONLY read observations strictly `<= T`. Modifying observations `> T` MUST leave fitted parameters, features, and predictions at cutoff `T` bit-for-bit identical.
- **Models:**
  - Baselines: `last_comparable`, `seasonal_naive`, `trailing_ma`
  - Intermittent (`ADI >= 1.32` or zero ratio >= 0.30): `croston_sba`, `tsb`
  - Smooth/seasonal (`history >= 28` days): `ets_holt_winters`
  - Cold start (`history < 7` days): explicit `low` / `insufficient` confidence fallback (`trailing_ma` / `manual`), hiding unreliable quantile bands when sample < 14 days.

---

## 6. First-Party API Contract (`/api/v1`)

- `GET /api/v1/health` (liveness) & `GET /api/v1/ready` (DB readiness, no secret exposure)
- `GET /api/v1/sample/overview`, `GET /api/v1/sample/inventory`, `GET /api/v1/sample/inventory/{sku}/projection`, `GET /api/v1/sample/forecast-lab`, `POST /api/v1/sample/planner/simulate`, `POST /api/v1/sample/export` (isolated read/ephemeral compute on seeded Indian demo store, never reads/writes tenant DB rows)
- `GET /api/v1/me`, `POST /api/v1/workspaces`, `GET /api/v1/workspaces`, `PATCH /api/v1/workspaces/{org_id}`
- `GET /api/v1/workspaces/{org_id}/members`, `PATCH /api/v1/workspaces/{org_id}/members/{member_id}`, `DELETE /api/v1/workspaces/{org_id}/members/{member_id}`
- `POST /api/v1/workspaces/{org_id}/invites`, `POST /api/v1/invites/accept`, `POST /api/v1/me/revoke-sessions`
- `GET /api/v1/imports/templates/{dataset_type}` (CSV/XLSX), `POST /api/v1/imports`, `POST /api/v1/imports/{id}/preview`, `POST /api/v1/imports/{id}/commit`, `GET /api/v1/imports/{id}/issues`, `GET /api/v1/imports/{id}/rejected.csv`, `POST /api/v1/imports/{id}/reverse`
- `GET/POST /api/v1/products`, `GET/POST /api/v1/locations`, `GET/POST /api/v1/suppliers`, `GET/POST /api/v1/stock`, `GET/POST /api/v1/purchase-orders`, `POST /api/v1/receipts`
- `GET /api/v1/integrations`, `POST /api/v1/integrations/shopify/connect`, `GET /api/v1/integrations/shopify/callback`, `POST /api/v1/integrations/{id}/sync`, `POST /api/v1/integrations/{id}/disconnect`, `POST /api/v1/integrations/shopify/webhooks`
- `POST /api/v1/forecasts`, `GET /api/v1/forecasts`, `GET /api/v1/backtests`, `GET /api/v1/jobs/{id}`, `POST /api/v1/jobs/{id}/resume`, `POST /api/v1/jobs/{id}/cancel`
- `GET /api/v1/overview`, `GET /api/v1/inventory`, `GET /api/v1/inventory/{sku}/projection`, `GET /api/v1/alerts`, `POST /api/v1/alerts/{id}/ack`
- `GET/POST /api/v1/plans`, `GET /api/v1/plans/{id}`, `PATCH /api/v1/plans/{id}/lines/{line_id}`, `POST /api/v1/plans/{id}/scenarios`, `POST /api/v1/plans/{id}/submit`, `POST /api/v1/plans/{id}/approve`, `POST /api/v1/plans/{id}/reject`, `POST /api/v1/plans/{id}/reopen`
- `POST /api/v1/exports`, `GET /api/v1/exports/{id}/download`, `GET /api/v1/reports/case-study`, `GET /api/v1/audit`
