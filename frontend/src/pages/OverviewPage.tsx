import { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  ClipboardCheck,
  IndianRupee,
  PackageX,
  RefreshCw,
  ShoppingCart,
  Sparkles,
  Upload,
  XCircle,
} from 'lucide-react';
import { apiFetch, buildQueryString } from '../lib/api';
import {
  cn,
  formatDate,
  formatDateTime,
  formatMoneyMinor,
  formatNumber,
  formatQty,
} from '../lib/format';
import { QUICK_SCENARIO_PRESETS } from '../lib/prompts';
import type { OverviewResponse } from '../types/api';
import { Badge, StatusFlagBadge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { Card, CardHeader, KpiCard } from '../components/ui/Card';
import { EmptyState, ErrorBanner } from '../components/ui/DataState';
import { AnimatedNumber, StaggerItem } from '../components/ui/Motion';
import { Input, Label, Select } from '../components/ui/Select';
import { PageSkeleton } from '../components/ui/Skeleton';
import { useToast } from '../components/ui/Toast';

export function OverviewPage({ isSampleMode = false }: { isSampleMode?: boolean }) {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const { toast } = useToast();

  const [locationCode, setLocationCode] = useState(() => searchParams.get('location_code') ?? '');
  const [supplierCode, setSupplierCode] = useState(() => searchParams.get('supplier_code') ?? '');
  const [category, setCategory] = useState(() => searchParams.get('category') ?? '');
  const [status, setStatus] = useState(() => searchParams.get('status') ?? '');

  // Sample mode interactive overrides
  const [sampleBudgetRupees, setSampleBudgetRupees] = useState(
    () => searchParams.get('budget') ?? '250000'
  );
  const [sampleDelayDays, setSampleDelayDays] = useState(
    () => searchParams.get('delay') ?? '0'
  );
  const [sampleDelayedSupplier, setSampleDelayedSupplier] = useState(
    () => searchParams.get('supplier') ?? ''
  );

  useEffect(() => {
    const st = searchParams.get('status');
    const loc = searchParams.get('location_code');
    const sup = searchParams.get('supplier_code');
    const cat = searchParams.get('category');
    const b = searchParams.get('budget');
    const d = searchParams.get('delay');
    const ds = searchParams.get('supplier');
    if (st !== null) setStatus(st);
    if (loc !== null) setLocationCode(loc);
    if (sup !== null) setSupplierCode(sup);
    if (cat !== null) setCategory(cat);
    if (b !== null) setSampleBudgetRupees(b);
    if (d !== null) setSampleDelayDays(d);
    if (ds !== null) setSampleDelayedSupplier(ds);
  }, [searchParams]);

  const prefix = isSampleMode ? '/sample' : '';
  const endpointBase = isSampleMode ? '/api/v1/sample/overview' : '/api/v1/overview';

  const queryParams = useMemo(() => {
    const base: Record<string, string | number | undefined> = {
      location_code: locationCode || undefined,
      supplier_code: supplierCode || undefined,
      category: category || undefined,
      status: status || undefined,
    };
    if (isSampleMode) {
      const budgetNum = Number(sampleBudgetRupees);
      if (Number.isFinite(budgetNum) && budgetNum > 0) {
        base.budget_minor = Math.round(budgetNum * 100);
      }
      const delayNum = Number(sampleDelayDays);
      if (Number.isFinite(delayNum) && delayNum > 0) {
        base.delay_days = delayNum;
      }
      if (sampleDelayedSupplier) {
        base.delayed_supplier = sampleDelayedSupplier;
      }
    }
    return base;
  }, [
    locationCode,
    supplierCode,
    category,
    status,
    isSampleMode,
    sampleBudgetRupees,
    sampleDelayDays,
    sampleDelayedSupplier,
  ]);

  const overviewQuery = useQuery<OverviewResponse, Error>({
    queryKey: ['overview', isSampleMode ? 'sample' : 'live', queryParams],
    queryFn: () =>
      apiFetch<OverviewResponse>(`${endpointBase}${buildQueryString(queryParams)}`, {
        skipAuth: isSampleMode,
      }),
    placeholderData: keepPreviousData,
  });

  const data = overviewQuery.data;

  const locationOptions = useMemo(() => {
    const opts = new Set<string>(data?.filter_options?.locations ?? []);
    data?.needs_attention.forEach((i) => opts.add(i.location_code));
    return [
      { value: '', label: 'All locations' },
      ...Array.from(opts)
        .sort()
        .map((c) => ({ value: c, label: c })),
    ];
  }, [data]);

  const supplierOptions = useMemo(() => {
    const map = new Map<string, string>();
    data?.filter_options?.suppliers?.forEach((s) => map.set(s.code, s.name));
    data?.risk_by_supplier.forEach((s) => map.set(s.supplier_code, s.supplier_name));
    return [
      { value: '', label: 'All suppliers' },
      ...Array.from(map.entries()).map(([code, name]) => ({
        value: code,
        label: name,
      })),
    ];
  }, [data]);

  const categoryOptions = useMemo(() => {
    const cats = data?.filter_options?.categories ?? [];
    return [
      { value: '', label: 'All categories' },
      ...cats.map((c) => ({ value: c, label: c })),
    ];
  }, [data]);

  const sortedNeedsAttention = useMemo(() => {
    if (!data?.needs_attention) return [];
    return [...data.needs_attention].sort((a, b) => {
      const da = a.days_to_shortage ?? Number.MAX_SAFE_INTEGER;
      const db = b.days_to_shortage ?? Number.MAX_SAFE_INTEGER;
      return da - db;
    });
  }, [data?.needs_attention]);

  if (overviewQuery.isLoading) {
    return <PageSkeleton rows={6} />;
  }

  if (overviewQuery.isError) {
    return (
      <div className="space-y-4">
        <h1 className="text-xl font-semibold text-[#102A33]">Inventory Overview</h1>
        <ErrorBanner error={overviewQuery.error} onRetry={() => overviewQuery.refetch()} />
      </div>
    );
  }

  if (!data) return null;

  const isCompletelyEmpty =
    !data.is_sample &&
    !data.data_readiness.has_sales_history &&
    !data.data_readiness.has_stock_snapshot &&
    data.needs_attention.length === 0;

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-xl sm:text-2xl font-semibold tracking-tight text-[#102A33]">
            Inventory &amp; Replenishment Overview
          </h1>
          <p className="mt-1 text-xs sm:text-sm text-[#415B63] tabular-nums">
            As of <strong className="text-[#102A33]">{formatDate(data.as_of_date)}</strong>
            {data.last_sync_at ? ` · Last updated ${formatDateTime(data.last_sync_at)}` : ''}
            {` · Currency ${data.currency}`}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() => overviewQuery.refetch()}
            loading={overviewQuery.isFetching}
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </Button>
          <Button size="sm" onClick={() => navigate(`${prefix}/planner`)}>
            Open Purchase Planner
            <ArrowRight className="h-3.5 w-3.5" />
          </Button>
        </div>
      </div>

      {/* Filters Bar */}
      <Card className="p-4">
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
          <div>
            <Label>Location</Label>
            <Select
              ariaLabel="Filter by location"
              value={locationCode}
              onValueChange={setLocationCode}
              options={locationOptions}
              className="w-full"
            />
          </div>
          <div>
            <Label>Supplier</Label>
            <Select
              ariaLabel="Filter by supplier"
              value={supplierCode}
              onValueChange={setSupplierCode}
              options={supplierOptions}
              className="w-full"
            />
          </div>
          {categoryOptions.length > 1 && (
            <div>
              <Label>Category</Label>
              <Select
                ariaLabel="Filter by category"
                value={category}
                onValueChange={setCategory}
                options={categoryOptions}
                className="w-full"
              />
            </div>
          )}
          <div>
            <Label>Status</Label>
            <Select
              ariaLabel="Filter by recommendation status"
              value={status}
              onValueChange={setStatus}
              options={[
                { value: '', label: 'All statuses' },
                { value: 'expedite_or_transfer', label: 'Expedite / Transfer' },
                { value: 'blocked_missing_cost', label: 'Missing Cost' },
                { value: 'deferred', label: 'Deferred (Budget)' },
                { value: 'ok', label: 'Funded / OK' },
              ]}
              className="w-full"
            />
          </div>
        </div>

        {isSampleMode && (
          <div className="mt-4 pt-4 border-t border-[#EDF3F1] space-y-3">
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 items-end">
              <div>
                <Label htmlFor="sample-budget">Sample cash budget ({data.currency})</Label>
                <Input
                  id="sample-budget"
                  type="number"
                  min={0}
                  step={5000}
                  value={sampleBudgetRupees}
                  onChange={(e) => setSampleBudgetRupees(e.target.value)}
                />
              </div>
              <div>
                <Label>Simulate delayed supplier</Label>
                <Select
                  ariaLabel="Simulate delayed supplier"
                  value={sampleDelayedSupplier}
                  onValueChange={setSampleDelayedSupplier}
                  options={[
                    { value: '', label: 'No supplier delay' },
                    ...supplierOptions.filter((o) => o.value !== ''),
                  ]}
                  className="w-full"
                />
              </div>
              <div>
                <Label htmlFor="sample-delay-days">Supplier delay (days)</Label>
                <Input
                  id="sample-delay-days"
                  type="number"
                  min={0}
                  max={30}
                  value={sampleDelayDays}
                  onChange={(e) => setSampleDelayDays(e.target.value)}
                />
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2 pt-1">
              <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-[#415B63]">
                <Sparkles className="h-3 w-3 text-[#006C60]" />
                Quick scenario prompts:
              </span>
              {QUICK_SCENARIO_PRESETS.map((preset) => {
                const isActive =
                  preset.id !== 'festive-spike' &&
                  sampleBudgetRupees === preset.budgetMajor &&
                  sampleDelayDays === preset.delayDays &&
                  sampleDelayedSupplier === preset.delayedSupplier;
                return (
                  <button
                    key={preset.id}
                    type="button"
                    title={preset.shortHint}
                    onClick={() => {
                      if (preset.id === 'festive-spike') {
                        toast({
                          title: 'Opening Festive +25% Spike in Planner',
                          description: preset.shortHint,
                          tone: 'blue',
                        });
                        navigate(
                          `/sample/planner?budget=${preset.budgetMajor}&promo=${preset.promoUplift}&service=${preset.serviceTarget}`
                        );
                        return;
                      }
                      setSampleBudgetRupees(preset.budgetMajor);
                      setSampleDelayDays(preset.delayDays);
                      setSampleDelayedSupplier(preset.delayedSupplier);
                      toast({
                        title: `Applied "${preset.label}"`,
                        description: preset.shortHint,
                        tone: 'teal',
                      });
                    }}
                    className={cn(
                      'rounded-full border px-2.5 py-1 text-[11px] font-medium transition-colors cursor-pointer',
                      isActive
                        ? 'bg-[#102A33] text-white border-[#102A33]'
                        : 'bg-[#FAFDFC] text-[#25434D] border-[#D5E0DD] hover:bg-[#E6F4F2] hover:border-[#B2DDD6]'
                    )}
                  >
                    {preset.label}
                  </button>
                );
              })}
            </div>
          </div>
        )}
      </Card>

      {isCompletelyEmpty ? (
        <EmptyState
          title="Your workspace has no inventory or sales data yet"
          description="Upload CSV/XLSX files for sales history, current stock snapshot, and supplier costs — or explore the interactive Indian sample store."
          icon={<Upload className="h-5 w-5" />}
          action={
            <>
              <Button onClick={() => navigate('/imports')}>Upload CSV / XLSX data</Button>
              <Button variant="outline" onClick={() => navigate('/sample/overview')}>
                Explore sample store
              </Button>
            </>
          }
        />
      ) : (
        <>
          {/* 4 Core KPIs */}
          <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
            <StaggerItem index={0}>
              <KpiCard
                label="Stock value at known cost"
                tone="teal"
                icon={<IndianRupee className="h-4 w-4" />}
                value={
                  data.kpis.stock_value_minor !== null ? (
                    <AnimatedNumber
                      value={data.kpis.stock_value_minor}
                      formatter={(v) => formatMoneyMinor(Math.round(v), data.currency)}
                    />
                  ) : (
                    'No costed stock'
                  )
                }
                subtext={`${formatNumber(data.kpis.skus_with_known_cost, 0, data.currency)} costed · ${formatNumber(
                  data.kpis.skus_missing_cost,
                  0,
                  data.currency
                )} missing cost`}
              />
            </StaggerItem>

            <StaggerItem index={1}>
              <KpiCard
                label="SKUs at risk before delivery"
                tone={data.kpis.skus_at_risk_before_delivery > 0 ? 'red' : 'teal'}
                icon={<PackageX className="h-4 w-4" />}
                value={
                  <AnimatedNumber
                    value={data.kpis.skus_at_risk_before_delivery}
                    formatter={(v) => formatNumber(Math.round(v), 0, data.currency)}
                  />
                }
                subtext="Projected stockout inside supplier lead time"
              />
            </StaggerItem>

            <StaggerItem index={2}>
              <KpiCard
                label="Recommended purchase spend"
                tone="blue"
                icon={<ShoppingCart className="h-4 w-4" />}
                value={
                  <AnimatedNumber
                    value={data.kpis.recommended_purchase_spend_minor}
                    formatter={(v) => formatMoneyMinor(Math.round(v), data.currency)}
                  />
                }
                subtext={`Across ${formatNumber(
                  data.kpis.recommended_sku_count,
                  0,
                  data.currency
                )} SKUs needing order`}
              />
            </StaggerItem>

            <StaggerItem index={3}>
              <KpiCard
                label="Unresolved data issues"
                tone={data.kpis.unresolved_data_issues > 0 ? 'amber' : 'teal'}
                icon={<AlertTriangle className="h-4 w-4" />}
                value={
                  <AnimatedNumber
                    value={data.kpis.unresolved_data_issues}
                    formatter={(v) => formatNumber(Math.round(v), 0, data.currency)}
                  />
                }
                subtext={`${formatNumber(
                  data.kpis.stale_snapshot_count,
                  0,
                  data.currency
                )} stale stock snapshots`}
              />
            </StaggerItem>
          </div>

          {/* Data Readiness Checklist + Risk by Supplier */}
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            <Card className="lg:col-span-2">
              <CardHeader
                title="Data readiness checklist"
                description="All four operational prerequisites required before releasing an approved purchase order."
                actions={
                  data.data_readiness.can_approve_purchase_plan ? (
                    <Badge tone="teal">Ready for purchase approval</Badge>
                  ) : (
                    <Badge tone="amber">Action required before approval</Badge>
                  )
                }
              />
              <div className="p-4 sm:p-5 space-y-3">
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-sm">
                  {[
                    {
                      ok: data.data_readiness.has_sales_history,
                      label: 'Historical sales imported',
                    },
                    {
                      ok: data.data_readiness.has_stock_snapshot,
                      label: 'Current stock snapshot loaded',
                    },
                    {
                      ok: data.data_readiness.has_supplier_costs,
                      label: 'Supplier unit costs & lead times set',
                    },
                    {
                      ok: data.data_readiness.has_open_pos_or_confirmed_none,
                      label: 'Open POs imported (or confirmed zero)',
                    },
                  ].map((chk) => (
                    <div
                      key={chk.label}
                      className="flex items-center gap-2.5 rounded-lg border border-[#EDF3F1] bg-[#FAFDFC] px-3 py-2.5"
                    >
                      {chk.ok ? (
                        <CheckCircle2 className="h-4 w-4 text-[#006C60] shrink-0" />
                      ) : (
                        <XCircle className="h-4 w-4 text-[#B32635] shrink-0" />
                      )}
                      <span className="text-xs font-medium text-[#102A33]">{chk.label}</span>
                    </div>
                  ))}
                </div>

                {data.data_readiness.blocking_reasons.length > 0 && (
                  <div className="rounded-lg border border-[#F0D3A0] bg-[#FDF3E3] p-3 text-xs text-[#875000] space-y-1">
                    <div className="font-semibold flex items-center gap-1.5">
                      <ClipboardCheck className="h-3.5 w-3.5" />
                      Blocking reasons
                    </div>
                    <ul className="list-disc pl-4 space-y-0.5">
                      {data.data_readiness.blocking_reasons.map((reason) => (
                        <li key={reason}>{reason}</li>
                      ))}
                    </ul>
                    {!isSampleMode && (
                      <div className="pt-1">
                        <Link to="/imports" className="underline font-medium">
                          Resolve in Imports &amp; Sync →
                        </Link>
                      </div>
                    )}
                  </div>
                )}
              </div>
            </Card>

            <Card>
              <CardHeader
                title="Supplier risk summary"
                description="At-risk SKUs & recommended spend by supplier"
              />
              <div className="divide-y divide-[#EDF3F1]">
                {data.risk_by_supplier.length === 0 ? (
                  <div className="p-5 text-xs text-[#415B63]">No supplier risk entries found.</div>
                ) : (
                  data.risk_by_supplier.map((sup) => (
                    <button
                      key={sup.supplier_code}
                      type="button"
                      onClick={() =>
                        setSupplierCode((prev) =>
                          prev === sup.supplier_code ? '' : sup.supplier_code
                        )
                      }
                      className="w-full text-left px-4 py-3 hover:bg-[#F5F8F7] transition-colors flex items-center justify-between gap-3 cursor-pointer"
                    >
                      <div className="min-w-0">
                        <div className="text-sm font-medium text-[#102A33] truncate">
                          {sup.supplier_name}
                        </div>
                        <div className="text-xs text-[#415B63] tabular-nums">
                          {sup.supplier_code} ·{' '}
                          <span
                            className={
                              sup.at_risk_skus > 0 ? 'text-[#B32635] font-medium' : ''
                            }
                          >
                            {sup.at_risk_skus} at-risk SKUs
                          </span>
                        </div>
                      </div>
                      <div className="text-sm font-semibold text-[#102A33] tabular-nums whitespace-nowrap">
                        {formatMoneyMinor(sup.spend_minor, data.currency)}
                      </div>
                    </button>
                  ))
                )}
              </div>
            </Card>
          </div>

          {/* Needs Attention Table + Mobile Cards */}
          <Card>
            <CardHeader
              title="Needs attention"
              description="Sorted by earliest projected stockout date (time to shortage)."
              actions={
                <Link
                  to={`${prefix}/inventory`}
                  className="text-xs font-medium text-[#006C60] hover:underline"
                >
                  View all inventory →
                </Link>
              }
            />

            {sortedNeedsAttention.length === 0 ? (
              <div className="p-6 text-center text-sm text-[#415B63]">
                No SKUs match the selected filters in the attention queue.
              </div>
            ) : (
              <>
                {/* Desktop Table */}
                <div className="hidden md:block overflow-x-auto">
                  <table className="w-full text-left text-xs border-collapse tabular-nums">
                    <thead className="bg-[#EDF3F1] text-[#25434D] border-b border-[#D5E0DD]">
                      <tr>
                        <th className="px-4 py-2.5 font-semibold">SKU / Product</th>
                        <th className="px-3 py-2.5 font-semibold">Location</th>
                        <th className="px-3 py-2.5 font-semibold">Supplier</th>
                        <th className="px-3 py-2.5 font-semibold text-right">Available</th>
                        <th className="px-3 py-2.5 font-semibold text-right">Shortage</th>
                        <th className="px-3 py-2.5 font-semibold text-right">Uncovered</th>
                        <th className="px-3 py-2.5 font-semibold text-right">Rec. Order</th>
                        <th className="px-3 py-2.5 font-semibold text-right">Est. Cost</th>
                        <th className="px-3 py-2.5 font-semibold">Status</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#EDF3F1]">
                      {sortedNeedsAttention.map((row) => (
                        <tr
                          key={`${row.sku}-${row.location_code}`}
                          onClick={() =>
                            navigate(
                              `${prefix}/inventory/${encodeURIComponent(
                                row.sku
                              )}?location_code=${encodeURIComponent(row.location_code)}`
                            )
                          }
                          className="hover:bg-[#F5F8F7] cursor-pointer transition-colors"
                        >
                          <td className="px-4 py-3">
                            <div className="font-semibold text-[#102A33]">{row.sku}</div>
                            <div className="text-[#415B63] truncate max-w-[230px]">
                              {row.product_name}
                            </div>
                            <div className="text-[11px] text-[#415B63] mt-0.5">{row.reason}</div>
                          </td>
                          <td className="px-3 py-3 text-[#25434D] whitespace-nowrap">
                            {row.location_code}
                          </td>
                          <td className="px-3 py-3 text-[#25434D]">
                            {row.supplier_name || 'Unassigned'}
                          </td>
                          <td className="px-3 py-3 text-right font-medium text-[#102A33]">
                            {formatQty(row.available_stock, undefined, data.currency)}
                          </td>
                          <td className="px-3 py-3 text-right whitespace-nowrap">
                            {row.days_to_shortage !== null ? (
                              <div>
                                <span className="font-semibold text-[#B32635]">
                                  Day {row.days_to_shortage}
                                </span>
                                {row.earliest_shortfall_date && (
                                  <div className="text-[11px] text-[#415B63]">
                                    {formatDate(row.earliest_shortfall_date)}
                                  </div>
                                )}
                              </div>
                            ) : (
                              '—'
                            )}
                          </td>
                          <td className="px-3 py-3 text-right font-medium text-[#B32635]">
                            {Number(row.uncovered_units) > 0
                              ? formatQty(row.uncovered_units, undefined, data.currency)
                              : '0'}
                          </td>
                          <td className="px-3 py-3 text-right font-semibold text-[#102A33]">
                            {formatQty(row.recommended_order_qty, undefined, data.currency)}
                          </td>
                          <td className="px-3 py-3 text-right font-medium text-[#102A33] whitespace-nowrap">
                            {formatMoneyMinor(row.line_cost_minor, data.currency)}
                          </td>
                          <td className="px-3 py-3">
                            <StatusFlagBadge status={row.status_flag} />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                {/* Mobile Cards */}
                <div className="md:hidden divide-y divide-[#EDF3F1]">
                  {sortedNeedsAttention.map((row) => (
                    <Link
                      key={`${row.sku}-${row.location_code}`}
                      to={`${prefix}/inventory/${encodeURIComponent(
                        row.sku
                      )}?location_code=${encodeURIComponent(row.location_code)}`}
                      className="block p-4 hover:bg-[#F5F8F7] space-y-2"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <div className="text-sm font-semibold text-[#102A33]">{row.sku}</div>
                          <div className="text-xs text-[#415B63] truncate">{row.product_name}</div>
                        </div>
                        <StatusFlagBadge status={row.status_flag} />
                      </div>
                      <p className="text-xs text-[#25434D]">{row.reason}</p>
                      <div className="grid grid-cols-3 gap-2 pt-1 text-xs tabular-nums">
                        <div>
                          <span className="text-[#415B63] block">Available</span>
                          <strong className="text-[#102A33]">
                            {formatQty(row.available_stock, undefined, data.currency)}
                          </strong>
                        </div>
                        <div>
                          <span className="text-[#415B63] block">Rec. Order</span>
                          <strong className="text-[#102A33]">
                            {formatQty(row.recommended_order_qty, undefined, data.currency)}
                          </strong>
                        </div>
                        <div>
                          <span className="text-[#415B63] block">Est. Cost</span>
                          <strong className="text-[#102A33] whitespace-nowrap">
                            {formatMoneyMinor(row.line_cost_minor, data.currency)}
                          </strong>
                        </div>
                      </div>
                    </Link>
                  ))}
                </div>
              </>
            )}
          </Card>
        </>
      )}
    </div>
  );
}
