# StockMind | HTTP JSON Schemas (`/api/v1`)

All endpoints return JSON with `X-Request-Id` response header. All money fields use `*_minor` (integer minor units, e.g. paise for `INR`) alongside `currency`. All timestamps are UTC ISO-8601; business dates are `YYYY-MM-DD`.

---

## 1. Auth, Me & Workspaces

### `GET /api/v1/me`
Response `200`:
```json
{
  "user": { "id": "uuid", "email": "owner@example.com", "full_name": "Aarav Shah" },
  "active_workspace": {
    "id": "uuid",
    "name": "Kaveri Retail Distributors",
    "currency": "INR",
    "timezone": "Asia/Kolkata",
    "review_interval_days": 7,
    "default_unit": "unit",
    "service_level_target": 0.95,
    "two_person_review": true,
    "allow_solo_owner_approval": true,
    "retention_days": 365,
    "use_india_holidays": true
  },
  "role": "owner",
  "can_export": true,
  "workspaces": [
    { "id": "uuid", "name": "Kaveri Retail Distributors", "role": "owner", "can_export": true }
  ]
}
```

### `POST /api/v1/workspaces`
Body: `{ "name": "string", "currency": "INR", "timezone": "Asia/Kolkata", "review_interval_days": 7, "default_unit": "unit", "first_location_code": "BLR-WH1", "first_location_name": "Bengaluru Central" }`
Response `201`: `{ "workspace": { ... }, "default_location": { "id": "uuid", "code": "BLR-WH1", "name": "Bengaluru Central" } }`

### `PATCH /api/v1/workspaces/{org_id}`
Body: partial workspace settings (`name`, `review_interval_days`, `service_level_target`, `two_person_review`, `allow_solo_owner_approval`, `retention_days`, `use_india_holidays`).

### Members & Invites
- `GET /api/v1/workspaces/{org_id}/members` -> `{ "members": [{ "id", "user_id", "email", "full_name", "role", "can_export", "status", "created_at" }], "invitations": [{ "id", "email", "role", "can_export", "expires_at", "accepted_at" }] }`
- `PATCH /api/v1/workspaces/{org_id}/members/{member_id}` -> `{ "role"?, "can_export"? }`
- `DELETE /api/v1/workspaces/{org_id}/members/{member_id}`
- `POST /api/v1/workspaces/{org_id}/invites` -> `{ "email", "role", "can_export", "expires_in_hours": 72 }` -> returns `{ "invitation_id", "accept_token", "expires_at" }` (token returned once for shareable invite link `/invite?token=...`)
- `POST /api/v1/invites/accept` -> `{ "token": "..." }`
- `POST /api/v1/me/revoke-sessions` -> invalidates prior tokens via `auth_revoked_after = now()`.

---

## 2. Overview & Needs Attention

### `GET /api/v1/overview?location_code=&supplier_code=&category=&status=`
(And `GET /api/v1/sample/overview` with same query params + optional `?budget_minor=&delay_days=&delayed_supplier=`)
Response `200`:
```json
{
  "is_sample": false,
  "as_of_date": "2026-12-21",
  "last_sync_at": "2026-12-21T03:30:00Z",
  "currency": "INR",
  "kpis": {
    "stock_value_minor": 184520000,
    "skus_with_known_cost": 28,
    "skus_missing_cost": 2,
    "skus_at_risk_before_delivery": 6,
    "recommended_purchase_spend_minor": 24890000,
    "recommended_sku_count": 11,
    "unresolved_data_issues": 3,
    "stale_snapshot_count": 1
  },
  "data_readiness": {
    "has_sales_history": true,
    "has_stock_snapshot": true,
    "has_supplier_costs": true,
    "has_open_pos_or_confirmed_none": true,
    "can_approve_purchase_plan": true,
    "blocking_reasons": []
  },
  "needs_attention": [
    {
      "sku": "KM-TEA-250",
      "product_name": "Assam Gold CTC Tea 250g",
      "location_code": "BLR-WH1",
      "supplier_name": "Nilgiri Tea Co.",
      "available_stock": "42",
      "days_to_shortage": 2,
      "earliest_shortfall_date": "2026-12-23",
      "uncovered_units": "35",
      "recommended_order_qty": "120",
      "line_cost_minor": 1800000,
      "status_flag": "expedite_or_transfer",
      "reason": "Projected stockout day 2 before supplier L=7d delivery"
    }
  ],
  "risk_by_supplier": [
    { "supplier_code": "SUP-NILGIRI", "supplier_name": "Nilgiri Tea Co.", "at_risk_skus": 3, "spend_minor": 9400000 }
  ]
}
```

---

## 3. Inventory & SKU Detail

### `GET /api/v1/inventory?search=&location_code=&supplier_code=&category=&status=&sort_by=days_to_shortage&sort_dir=asc&page=1&page_size=25`
(And `GET /api/v1/sample/inventory`)
Response `200`:
```json
{
  "currency": "INR",
  "as_of_date": "2026-12-21",
  "total": 30,
  "page": 1,
  "page_size": 25,
  "items": [
    {
      "sku": "KM-TEA-250",
      "product_name": "Assam Gold CTC Tea 250g",
      "category": "Beverages",
      "location_code": "BLR-WH1",
      "supplier_code": "SUP-NILGIRI",
      "supplier_name": "Nilgiri Tea Co.",
      "base_unit": "pack",
      "as_of_at": "2026-12-21T02:00:00Z",
      "is_stale": false,
      "physical_on_hand": "60",
      "reserved_units": "12",
      "unavailable_units": "6",
      "available_stock": "42",
      "eligible_inbound": "0",
      "later_inbound": "40",
      "next_receipt_date": "2026-12-31",
      "daily_demand_p50": "18.5",
      "stock_cover_days": 2.3,
      "recommended_order_qty": "120",
      "line_cost_minor": 1800000,
      "unit_cost_minor": 15000,
      "status_flag": "expedite_or_transfer",
      "exceptions": ["Early shortage Day 2", "Later PO arriving Day 10"]
    }
  ]
}
```

### `GET /api/v1/inventory/{sku}/projection?location_code=&horizon_days=30&granularity=daily`
(And `GET /api/v1/sample/inventory/{sku}/projection`)
Response `200`:
```json
{
  "sku": "KM-TEA-250",
  "product_name": "Assam Gold CTC Tea 250g",
  "location_code": "BLR-WH1",
  "currency": "INR",
  "cutoff_date": "2026-12-21",
  "horizon_days": 30,
  "history": [
    { "date": "2026-12-01", "actual_sales": "19", "returns": "0", "is_promo": false, "stockout_censored": false }
  ],
  "forecast": [
    { "date": "2026-12-22", "p10": "12", "p50": "18.5", "p90": "26" }
  ],
  "daily_ledger": [
    {
      "day_index": 1,
      "date": "2026-12-22",
      "opening_stock": "42",
      "receipts_arriving": "0",
      "demand": "18.5",
      "closing_stock": "23.5",
      "unmet_demand": "0"
    }
  ],
  "replenishment": { ... },
  "explanation": { ... },
  "audit_history": [
    { "actor": "system", "action": "forecast_computed", "created_at": "2026-12-21T03:00:00Z", "detail": "..." }
  ]
}
```

---

## 4. Forecast Lab & Async Jobs

### `POST /api/v1/forecasts`
Body: `{ "cutoff_date"?: "2026-12-21", "horizon_days": 30, "granularity": "daily", "idempotency_key"?: "..." }`
Response `202`: `{ "job_id": "uuid", "run_id": "uuid", "status": "queued" }`

### `GET /api/v1/forecasts` & `GET /api/v1/backtests?segment=&horizon_days=&model_name=`
(And `GET /api/v1/sample/forecast-lab?segment=&horizon_days=`)
Response `200`:
```json
{
  "run_id": "uuid",
  "cutoff_date": "2026-12-21",
  "horizon_days": 30,
  "data_version": "sha256:...",
  "random_seed": 42,
  "segments": ["all", "steady", "seasonal", "intermittent", "cold_start"],
  "models": [
    {
      "model_name": "ets_holt_winters",
      "baseline_name": "seasonal_naive",
      "demand_segment": "steady",
      "horizon_days": 14,
      "mae": 2.41,
      "wape": 0.142,
      "signed_bias": 0.18,
      "interval_coverage": 0.89,
      "sample_size": 140,
      "is_winner": true,
      "sim_fill_rate": 0.972,
      "sim_stockout_days": 3,
      "sim_avg_inventory_minor": 4200000,
      "sim_cash_required_minor": 11500000
    }
  ],
  "sku_results": [ ... ]
}
```

### `GET /api/v1/jobs/{id}`, `POST /api/v1/jobs/{id}/resume`, `POST /api/v1/jobs/{id}/cancel`
Response `200`: `{ "id": "uuid", "job_type": "import_commit|forecast_run|plan_optimize|export", "status": "queued|running|completed|failed|cancelled", "progress_pct": 100, "cursor_offset": 100, "total_items": 100, "result_json": {...}, "error_message": null }`

---

## 5. Purchase Planner & Scenarios

### `POST /api/v1/plans`
Body: `{ "name": "Monday Replenishment W52", "budget_minor": 25000000, "location_codes": ["BLR-WH1"], "service_target": 0.95, "promo_uplift_pct": 0, "supplier_delay_days": 0, "delayed_supplier_code": null, "is_baseline": true }`
Response `201`: `{ "plan": { ... } }`

### `GET /api/v1/plans` & `GET /api/v1/plans/{id}`
(And `POST /api/v1/sample/planner/simulate` returning exact same `plan` shape without saving to tenant DB!)
Response `200`:
```json
{
  "id": "uuid",
  "version": 1,
  "name": "Monday Replenishment W52",
  "currency": "INR",
  "budget_minor": 25000000,
  "status": "draft",
  "stale_reason": null,
  "solver_used": "highs_milp",
  "is_feasible": true,
  "infeasibility_reason": null,
  "totals": {
    "unconstrained_cost_minor": 31200000,
    "funded_cost_minor": 24800000,
    "remaining_budget_minor": 200000,
    "funded_lines": 11,
    "deferred_lines": 3,
    "expedite_lines": 2,
    "blocked_missing_cost_lines": 1
  },
  "scenario_inputs": { "service_target": 0.95, "promo_uplift_pct": 0, "supplier_delay_days": 0, "delayed_supplier_code": null, "lead_time_multiplier": 1.0 },
  "lines": [
    {
      "id": "uuid",
      "sku": "KM-TEA-250",
      "product_name": "Assam Gold CTC Tea 250g",
      "location_code": "BLR-WH1",
      "supplier_code": "SUP-NILGIRI",
      "supplier_name": "Nilgiri Tea Co.",
      "available_stock": "42",
      "eligible_inbound": "0",
      "later_inbound": "40",
      "horizon_days": 14,
      "target_stock": "280",
      "raw_need": "238",
      "unconstrained_order_qty": "240",
      "recommended_order_qty": "240",
      "override_qty": null,
      "override_reason": null,
      "pack_size": "24",
      "moq": "48",
      "unit_cost_minor": 15000,
      "line_cost_minor": 3600000,
      "stock_cover_days": 2.3,
      "earliest_shortfall_date": "2026-12-23",
      "uncovered_units": "35",
      "latest_order_date": "2026-12-21",
      "status_flag": "expedite_or_transfer",
      "explanation": { ... }
    }
  ],
  "review_decisions": []
}
```

### Line Edit, Scenarios & Review Transitions
- `PATCH /api/v1/plans/{id}/lines/{line_id}`: `{ "expected_version": 1, "override_qty": "144", "override_reason": "Negotiated split truck" }` (returns `409 CONFLICT_VERSION_MISMATCH` if `expected_version != current`)
- `POST /api/v1/plans/{id}/scenarios`: `{ "name": "...", "budget_minor": 18000000, "service_target": 0.98, "promo_uplift_pct": 15, "supplier_delay_days": 4, "delayed_supplier_code": "SUP-NILGIRI" }` -> returns `{ "scenario_plan": ..., "diff": { "qty_deltas": [...], "cash_delta_minor": ..., "risk_delta_skus": ... } }`
- `POST /api/v1/plans/{id}/submit`: `{ "expected_version": 1, "comment": "..." }`
- `POST /api/v1/plans/{id}/approve`: `{ "expected_version": 2, "comment": "..." }`
- `POST /api/v1/plans/{id}/reject`: `{ "expected_version": 2, "comment": "Budget cap exceeded" }`
- `POST /api/v1/plans/{id}/reopen`: `{ "expected_version": 3, "comment": "..." }`

---

## 6. Suppliers, Imports, Connectors, Alerts, Exports & Audit

- `GET /api/v1/suppliers` (and `/api/v1/sample/suppliers`) -> suppliers with catalog SKU count, MOQ, min order value, contractual lead time, observed delay stats, cost history
- `GET /api/v1/imports/templates/{dataset_type}?format=csv|xlsx` (`sales_history|stock_snapshot|products_suppliers|open_pos|promotions`)
- `POST /api/v1/imports` (multipart file + `dataset_type` + optional `sheet_name`) -> returns `{ "batch_id", "sheets": [...], "detected_columns": [...], "suggested_mapping": {...}, "ambiguous_dates": [...] }`
- `POST /api/v1/imports/{id}/preview` -> `{ "column_mapping": {...}, "date_format_preference"?: "DMY|MDY", "sheet_name"?: "..." }` -> returns `{ "batch_id", "total_rows", "accepted_rows", "rejected_rows", "duplicate_rows", "proposed_changes": {...}, "issues": [...] }`
- `POST /api/v1/imports/{id}/commit` -> `{ "idempotency_key": "..." }` -> returns `{ "batch_id", "job_id", "status": "committed", "committed_rows": ... }`
- `GET /api/v1/imports/{id}/issues` & `GET /api/v1/imports/{id}/rejected.csv`
- `POST /api/v1/imports/{id}/reverse` -> reverses uncommitted-to-approved operational rows atomically without touching approved historical plan versions
- `GET /api/v1/integrations` -> connector cards (`shopify` showing `"connection_required"` or `"connected"` + `last_sync_at`)
- `POST /api/v1/integrations/shopify/connect` -> `{ "shop_domain": "my-store.myshopify.com" }` (returns OAuth URL when `SHOPIFY_CLIENT_ID` configured, or `422 CONNECTION_REQUIRED_CREDENTIALS` with instructions when absent; never fakes connected!)
- `POST /api/v1/integrations/{id}/sync`, `POST /api/v1/integrations/{id}/disconnect`
- `GET /api/v1/alerts`, `POST /api/v1/alerts/{id}/ack`
- `POST /api/v1/exports` -> `{ "export_type": "csv|xlsx|pdf", "resource_type": "plan", "resource_id": "uuid" }` -> returns `{ "export_id", "download_url" }`
- `GET /api/v1/audit` -> `{ "events": [...] }`
