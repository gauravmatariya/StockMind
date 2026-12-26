export type Role = 'owner' | 'planner' | 'approver' | 'viewer';

export type CalendarType = 'calendar_days' | 'working_days';

export type DemandSegment =
  | 'steady'
  | 'seasonal'
  | 'intermittent'
  | 'cold_start'
  | 'discontinued';

export type ConfidenceLevel = 'standard' | 'low' | 'insufficient' | 'manual';

export type RecommendationStatus =
  | 'ok'
  | 'expedite_or_transfer'
  | 'deferred'
  | 'blocked_missing_cost'
  | 'zero_need'
  | 'infeasible';

export type PlanStatus = 'draft' | 'in_review' | 'approved' | 'rejected' | 'stale';

export interface ApiErrorDetail {
  code: string;
  message: string;
  request_id?: string;
  details?: Record<string, unknown>;
}

export interface ApiErrorEnvelope {
  error: ApiErrorDetail;
}

export interface UserProfile {
  id: string;
  email: string;
  full_name: string | null;
}

export interface WorkspaceSummary {
  id: string;
  name: string;
  role: Role;
  can_export: boolean;
}

export interface WorkspaceDetail {
  id: string;
  name: string;
  currency: string;
  timezone: string;
  review_interval_days: number;
  default_unit: string;
  service_level_target: number;
  two_person_review: boolean;
  allow_solo_owner_approval: boolean;
  retention_days: number;
  use_india_holidays: boolean;
}

export interface MeResponse {
  user: UserProfile;
  active_workspace: WorkspaceDetail | null;
  role: Role | null;
  can_export: boolean;
  workspaces: WorkspaceSummary[];
}

export interface CreateWorkspacePayload {
  name: string;
  currency: string;
  timezone: string;
  review_interval_days: number;
  default_unit: string;
  first_location_code: string;
  first_location_name: string;
}

export interface CreateWorkspaceResponse {
  workspace: WorkspaceDetail;
  default_location: {
    id: string;
    code: string;
    name: string;
  };
}

export interface UpdateWorkspacePayload {
  name?: string;
  review_interval_days?: number;
  service_level_target?: number;
  two_person_review?: boolean;
  allow_solo_owner_approval?: boolean;
  retention_days?: number;
  use_india_holidays?: boolean;
}

export interface WorkspaceMember {
  id: string;
  user_id: string;
  email: string;
  full_name: string | null;
  role: Role;
  can_export: boolean;
  status: string;
  created_at: string;
}

export interface WorkspaceInvitation {
  id: string;
  email: string;
  role: Role;
  can_export: boolean;
  expires_at: string;
  accepted_at: string | null;
}

export interface MembersResponse {
  members: WorkspaceMember[];
  invitations: WorkspaceInvitation[];
}

export interface CreateInvitePayload {
  email: string;
  role: Role;
  can_export: boolean;
  expires_in_hours: number;
}

export interface CreateInviteResponse {
  invitation_id: string;
  accept_token: string;
  expires_at: string;
}

export interface OverviewKpis {
  stock_value_minor: number | null;
  skus_with_known_cost: number;
  skus_missing_cost: number;
  skus_at_risk_before_delivery: number;
  recommended_purchase_spend_minor: number;
  recommended_sku_count: number;
  unresolved_data_issues: number;
  stale_snapshot_count: number;
}

export interface DataReadiness {
  has_sales_history: boolean;
  has_stock_snapshot: boolean;
  has_supplier_costs: boolean;
  has_open_pos_or_confirmed_none: boolean;
  can_approve_purchase_plan: boolean;
  blocking_reasons: string[];
}

export interface NeedsAttentionItem {
  sku: string;
  product_name: string;
  location_code: string;
  supplier_name: string | null;
  supplier_code?: string | null;
  available_stock: string;
  days_to_shortage: number | null;
  earliest_shortfall_date: string | null;
  uncovered_units: string;
  recommended_order_qty: string;
  line_cost_minor: number | null;
  status_flag: RecommendationStatus;
  reason: string;
}

export interface RiskBySupplierItem {
  supplier_code: string;
  supplier_name: string;
  at_risk_skus: number;
  spend_minor: number;
}

export interface OverviewResponse {
  is_sample: boolean;
  as_of_date: string;
  last_sync_at: string | null;
  currency: string;
  kpis: OverviewKpis;
  data_readiness: DataReadiness;
  needs_attention: NeedsAttentionItem[];
  risk_by_supplier: RiskBySupplierItem[];
  filter_options?: {
    locations?: string[];
    suppliers?: Array<{ code: string; name: string }>;
    categories?: string[];
  };
}

export interface InventoryItem {
  sku: string;
  product_name: string;
  category: string;
  location_code: string;
  supplier_code: string | null;
  supplier_name: string | null;
  base_unit: string;
  as_of_at: string | null;
  is_stale: boolean;
  physical_on_hand: string;
  reserved_units: string;
  unavailable_units: string;
  available_stock: string;
  eligible_inbound: string;
  later_inbound: string;
  next_receipt_date: string | null;
  daily_demand_p50: string | null;
  stock_cover_days: number | null;
  recommended_order_qty: string;
  line_cost_minor: number | null;
  unit_cost_minor: number | null;
  status_flag: RecommendationStatus;
  exceptions: string[];
}

export interface InventoryResponse {
  currency: string;
  as_of_date: string;
  total: number;
  page: number;
  page_size: number;
  items: InventoryItem[];
}

export interface SkuHistoryPoint {
  date: string;
  actual_sales: string;
  returns: string;
  is_promo: boolean;
  stockout_censored: boolean;
}

export interface SkuForecastPoint {
  date: string;
  p10: string | null;
  p50: string;
  p90: string | null;
}

export interface DailyLedgerPoint {
  day_index: number;
  date: string;
  opening_stock: string;
  receipts_arriving: string;
  demand: string;
  closing_stock: string;
  unmet_demand: string;
}

export interface BacktestModelMetric {
  model_name: string;
  baseline_name: string;
  demand_segment: DemandSegment;
  horizon_days: number;
  mae: number;
  wape: number | null;
  signed_bias: number;
  interval_coverage: number | null;
  sample_size: number;
  is_winner: boolean;
  sim_fill_rate?: number | null;
  sim_stockout_days?: number | null;
  sim_avg_inventory_minor?: number | null;
  sim_cash_required_minor?: number | null;
}

export interface SkuReplenishmentSummary {
  available_stock?: string;
  eligible_inbound?: string;
  later_inbound?: string;
  expected_demand_h?: string;
  safety_stock_used?: string;
  target_stock?: string;
  raw_need_base?: string;
  raw_need_purchase?: string;
  unconstrained_order_qty?: string;
  recommended_order_qty?: string;
  packs_ordered?: number;
  pack_size_units?: string;
  moq_units?: string;
  purchase_unit?: string;
  base_unit?: string;
  unit_conversion_factor?: string;
  unit_cost_minor?: number | null;
  line_cost_minor?: number | null;
  lead_time_days?: number;
  review_interval_days?: number;
  calendar_type?: CalendarType;
  stock_cover_days?: number | null;
  expedite_or_transfer?: boolean;
  earliest_shortfall_date?: string | null;
  uncovered_units?: string;
  latest_feasible_order_date?: string | null;
  status_flag?: RecommendationStatus;
}

export interface SkuForecastExplanation {
  selected_model?: string;
  model_version?: string;
  demand_segment?: DemandSegment;
  confidence_level?: ConfidenceLevel;
  history_days?: number;
  non_zero_days?: number;
  closed_days_excluded?: number;
  stockout_days_flagged?: number;
  returns_excluded_units?: string;
  outlier_dates?: string[];
  assumptions?: string[];
  limitations?: string[];
  backtest_comparison?: BacktestModelMetric[];
}

export interface AuditHistoryEntry {
  actor: string;
  action: string;
  created_at: string;
  detail: string;
}

export interface SkuProjectionResponse {
  sku: string;
  product_name: string;
  location_code: string;
  available_locations?: string[];
  currency: string;
  cutoff_date: string;
  horizon_days: number;
  history: SkuHistoryPoint[];
  forecast: SkuForecastPoint[];
  daily_ledger: DailyLedgerPoint[];
  replenishment: SkuReplenishmentSummary;
  explanation: SkuForecastExplanation;
  audit_history: AuditHistoryEntry[];
}

export interface ForecastLabSkuResult {
  sku: string;
  product_name?: string;
  location_code?: string;
  demand_segment: DemandSegment;
  selected_model: string;
  confidence_level: ConfidenceLevel;
  history_days?: number;
  mae?: number | null;
  wape?: number | null;
  signed_bias?: number | null;
  interval_coverage?: number | null;
}

export interface ForecastLabResponse {
  run_id: string | null;
  cutoff_date: string;
  horizon_days: number;
  data_version?: string | null;
  random_seed?: number | null;
  segments: string[];
  models: BacktestModelMetric[];
  sku_results: ForecastLabSkuResult[];
  insufficient_history_note?: string | null;
}

export interface JobStatusResponse {
  id: string;
  job_type: 'import_commit' | 'forecast_run' | 'plan_optimize' | 'export';
  status: 'queued' | 'running' | 'completed' | 'failed' | 'cancelled';
  progress_pct: number;
  cursor_offset: number;
  total_items: number;
  result_json: Record<string, unknown> | null;
  error_message: string | null;
}

export interface PlanLine {
  id: string;
  sku: string;
  product_name: string;
  location_code: string;
  supplier_code: string | null;
  supplier_name: string | null;
  available_stock: string;
  eligible_inbound: string;
  later_inbound: string;
  horizon_days: number;
  target_stock: string;
  raw_need: string;
  unconstrained_order_qty: string;
  recommended_order_qty: string;
  override_qty: string | null;
  override_reason: string | null;
  pack_size: string;
  moq: string;
  unit_cost_minor: number | null;
  line_cost_minor: number;
  stock_cover_days: number | null;
  earliest_shortfall_date: string | null;
  uncovered_units: string;
  latest_order_date: string | null;
  status_flag: RecommendationStatus;
  explanation: Record<string, unknown>;
}

export interface PlanReviewDecision {
  id?: string;
  actor_email?: string;
  actor?: string;
  decision: string;
  comment: string | null;
  policy_rule?: string | null;
  version?: number;
  created_at: string;
}

export interface PurchasePlan {
  id: string;
  version: number;
  name: string;
  currency: string;
  budget_minor: number | null;
  status: PlanStatus;
  stale_reason: string | null;
  solver_used: string;
  is_feasible: boolean;
  infeasibility_reason: string | null;
  created_by?: string | null;
  submitted_by?: string | null;
  totals: {
    unconstrained_cost_minor: number;
    funded_cost_minor: number;
    remaining_budget_minor: number | null;
    funded_lines: number;
    deferred_lines: number;
    expedite_lines: number;
    blocked_missing_cost_lines: number;
  };
  scenario_inputs: {
    service_target: number;
    promo_uplift_pct: number;
    supplier_delay_days: number;
    delayed_supplier_code: string | null;
    lead_time_multiplier?: number;
  };
  lines: PlanLine[];
  review_decisions: PlanReviewDecision[];
}

export interface PlanSummaryItem {
  id: string;
  version: number;
  name: string;
  currency: string;
  budget_minor: number | null;
  status: PlanStatus;
  updated_at?: string;
  created_at?: string;
}

export interface ScenarioCompareResponse {
  scenario_plan: PurchasePlan;
  diff: {
    qty_deltas: Array<{
      sku: string;
      location_code: string;
      baseline_qty: string;
      scenario_qty: string;
      delta_qty: string;
    }>;
    cash_delta_minor: number;
    risk_delta_skus: number;
  };
}

export interface SupplierCostHistoryEntry {
  sku: string;
  product_name?: string;
  effective_date: string;
  unit_cost_minor: number;
  previous_cost_minor?: number | null;
  currency: string;
}

export interface SupplierCatalogMapping {
  sku: string;
  product_name?: string;
  base_unit: string;
  purchase_unit: string;
  unit_conversion_factor: string;
  moq_units: string;
  pack_size_units: string;
  unit_cost_minor: number | null;
  currency: string;
}

export interface SupplierRecord {
  id?: string;
  supplier_code: string;
  supplier_name: string;
  currency: string;
  contractual_lead_time_days: number;
  observed_avg_lead_time_days: number | null;
  observed_delay_days: number | null;
  calendar_type: CalendarType;
  min_order_value_minor: number;
  landed_charge_minor: number;
  sku_count: number;
  catalog_mappings?: SupplierCatalogMapping[];
  cost_history?: SupplierCostHistoryEntry[];
}

export interface SuppliersResponse {
  suppliers: SupplierRecord[];
}

export type ImportDatasetType =
  | 'sales_history'
  | 'stock_snapshot'
  | 'products_suppliers'
  | 'open_pos'
  | 'promotions';

export interface ImportUploadResponse {
  batch_id: string;
  sheets: string[];
  detected_columns: string[];
  suggested_mapping: Record<string, string>;
  ambiguous_dates: string[];
}

export interface ImportIssue {
  row_number?: number | null;
  column?: string | null;
  severity: 'error' | 'warning' | 'info';
  code: string;
  message: string;
}

export interface ImportPreviewResponse {
  batch_id: string;
  total_rows: number;
  accepted_rows: number;
  rejected_rows: number;
  duplicate_rows: number;
  proposed_changes: Record<string, number | string>;
  issues: ImportIssue[];
}

export interface ImportCommitResponse {
  batch_id: string;
  job_id: string | null;
  status: string;
  committed_rows: number;
}

export interface IntegrationCard {
  id: string;
  provider: 'shopify' | string;
  status: 'connection_required' | 'connected' | 'error' | 'disconnected' | string;
  shop_domain: string | null;
  last_sync_at: string | null;
  last_error: string | null;
  instructions?: string | null;
}

export interface IntegrationsResponse {
  integrations: IntegrationCard[];
}

export interface AlertItem {
  id: string;
  alert_type: 'stockout_risk' | 'inbound_delay' | 'stale_feed' | 'unusual_demand' | string;
  severity: 'critical' | 'warning' | 'info';
  title: string;
  message: string;
  sku: string | null;
  location_code: string | null;
  supplier_code: string | null;
  acknowledged_at: string | null;
  acknowledged_by: string | null;
  created_at: string;
}

export interface AlertsResponse {
  alerts: AlertItem[];
}

export interface AuditEvent {
  id: string;
  actor_email: string | null;
  actor_id?: string | null;
  action: string;
  resource_type: string;
  resource_id: string | null;
  policy_rule?: string | null;
  request_id?: string | null;
  details: Record<string, unknown>;
  created_at: string;
}

export interface AuditResponse {
  events: AuditEvent[];
}

export interface ExportCreateResponse {
  export_id: string;
  download_url: string;
}
