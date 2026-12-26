import { useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  HelpCircle,
  History,
  PackageCheck,
} from 'lucide-react';
import { apiFetch, buildQueryString } from '../lib/api';
import {
  formatDate,
  formatDateTime,
  formatMoneyMinor,
  formatNumber,
  formatPercent,
  formatQty,
  formatWape,
} from '../lib/format';
import type { SkuProjectionResponse } from '../types/api';
import { ForecastChart } from '../components/ForecastChart';
import { Badge, ConfidenceBadge, StatusFlagBadge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { Card, CardHeader } from '../components/ui/Card';
import { ErrorBanner } from '../components/ui/DataState';
import { Dialog, DialogContent, DialogTrigger } from '../components/ui/Dialog';
import { Select } from '../components/ui/Select';
import { PageSkeleton } from '../components/ui/Skeleton';

export function SkuDetailPage({ isSampleMode = false }: { isSampleMode?: boolean }) {
  const { sku = '' } = useParams<{ sku: string }>();
  const [searchParams, setSearchParams] = useSearchParams();

  const locationCode = searchParams.get('location_code') ?? '';
  const [horizonDays, setHorizonDays] = useState('30');

  const prefix = isSampleMode ? '/sample' : '';
  const decodedSku = decodeURIComponent(sku);
  const endpoint = isSampleMode
    ? `/api/v1/sample/inventory/${encodeURIComponent(decodedSku)}/projection`
    : `/api/v1/inventory/${encodeURIComponent(decodedSku)}/projection`;

  const qs = buildQueryString({
    location_code: locationCode || undefined,
    horizon_days: horizonDays,
    granularity: 'daily',
  });

  const detailQuery = useQuery<SkuProjectionResponse, Error>({
    queryKey: ['sku-projection', isSampleMode ? 'sample' : 'live', decodedSku, qs],
    queryFn: () =>
      apiFetch<SkuProjectionResponse>(`${endpoint}${qs}`, {
        skipAuth: isSampleMode,
      }),
    enabled: Boolean(decodedSku),
    placeholderData: (prev) => (prev && prev.sku === decodedSku ? prev : undefined),
  });

  if (detailQuery.isLoading) {
    return <PageSkeleton rows={6} />;
  }

  if (detailQuery.isError) {
    return (
      <div className="space-y-4">
        <Link
          to={`${prefix}/inventory`}
          className="inline-flex items-center gap-1.5 text-xs font-medium text-[#006C60] hover:underline"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Back to inventory
        </Link>
        <ErrorBanner error={detailQuery.error} onRetry={() => detailQuery.refetch()} />
      </div>
    );
  }

  const data = detailQuery.data;
  if (!data) return null;

  const rep = data.replenishment ?? {};
  const exp = data.explanation ?? {};

  return (
    <div className="space-y-6">
      {/* Breadcrumb & Header */}
      <div className="space-y-3">
        <Link
          to={`${prefix}/inventory`}
          className="inline-flex items-center gap-1.5 text-xs font-medium text-[#006C60] hover:underline"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Back to inventory
        </Link>

        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-xl sm:text-2xl font-semibold text-[#102A33] tracking-tight">
                {data.sku} — {data.product_name}
              </h1>
              {rep.status_flag && <StatusFlagBadge status={rep.status_flag} />}
              {exp.confidence_level && <ConfidenceBadge level={exp.confidence_level} />}
            </div>
            <p className="text-xs sm:text-sm text-[#415B63] tabular-nums">
              Location <strong className="text-[#102A33]">{data.location_code}</strong> · Cutoff{' '}
              <strong className="text-[#102A33]">{formatDate(data.cutoff_date)}</strong> · Model{' '}
              <span className="font-mono text-xs">{exp.selected_model || 'auto'}</span>
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {data.available_locations && data.available_locations.length > 1 && (
              <Select
                ariaLabel="Select warehouse location"
                value={data.location_code}
                onValueChange={(nextLoc) => {
                  const next = new URLSearchParams(searchParams);
                  next.set('location_code', nextLoc);
                  setSearchParams(next);
                }}
                options={data.available_locations.map((loc) => ({ value: loc, label: loc }))}
              />
            )}

            <Select
              ariaLabel="Projection horizon"
              value={horizonDays}
              onValueChange={setHorizonDays}
              options={[
                { value: '7', label: '7-day horizon' },
                { value: '14', label: '14-day horizon' },
                { value: '30', label: '30-day horizon' },
                { value: '90', label: '90-day horizon' },
              ]}
            />

            {/* Explain Forecast Drawer */}
            <Dialog>
              <DialogTrigger asChild>
                <Button variant="outline" size="md">
                  <HelpCircle className="h-4 w-4 text-[#315AC3]" />
                  Explain forecast
                </Button>
              </DialogTrigger>
              <DialogContent
                variant="drawer"
                title={`Forecast explanation — ${data.sku}`}
                description={`Model ${exp.selected_model ?? 'auto'} (${exp.model_version ?? 'v1'}) · Cutoff ${formatDate(data.cutoff_date)}`}
              >
                <div className="space-y-5 text-xs">
                  <div className="grid grid-cols-2 gap-3 tabular-nums">
                    <div className="rounded-lg border border-[#D5E0DD] p-3">
                      <div className="text-[#415B63]">Demand segment</div>
                      <div className="text-sm font-semibold text-[#102A33] capitalize mt-0.5">
                        {exp.demand_segment ?? '—'}
                      </div>
                    </div>
                    <div className="rounded-lg border border-[#D5E0DD] p-3">
                      <div className="text-[#415B63]">Confidence level</div>
                      <div className="mt-1">
                        {exp.confidence_level ? (
                          <ConfidenceBadge level={exp.confidence_level} />
                        ) : (
                          '—'
                        )}
                      </div>
                    </div>
                    <div className="rounded-lg border border-[#D5E0DD] p-3">
                      <div className="text-[#415B63]">History / Non-zero days</div>
                      <div className="text-sm font-semibold text-[#102A33] mt-0.5">
                        {exp.history_days ?? '—'}d / {exp.non_zero_days ?? '—'}d
                      </div>
                    </div>
                    <div className="rounded-lg border border-[#D5E0DD] p-3">
                      <div className="text-[#415B63]">Stockout-censored / Closed</div>
                      <div className="text-sm font-semibold text-[#102A33] mt-0.5">
                        {exp.stockout_days_flagged ?? 0}d censored · {exp.closed_days_excluded ?? 0}d
                        closed
                      </div>
                    </div>
                  </div>

                  {exp.returns_excluded_units !== undefined && (
                    <div className="rounded-lg bg-[#F5F8F7] border border-[#D5E0DD] p-3 text-[#25434D]">
                      Returns excluded from demand training:{' '}
                      <strong className="tabular-nums">
                        {formatQty(exp.returns_excluded_units, rep.base_unit, data.currency)}
                      </strong>
                    </div>
                  )}

                  {exp.assumptions && exp.assumptions.length > 0 && (
                    <div>
                      <h3 className="font-semibold text-[#102A33] mb-1.5">Model assumptions</h3>
                      <ul className="list-disc pl-4 space-y-1 text-[#25434D]">
                        {exp.assumptions.map((a) => (
                          <li key={a}>{a}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {exp.limitations && exp.limitations.length > 0 && (
                    <div>
                      <h3 className="font-semibold text-[#875000] mb-1.5">
                        Limitations &amp; caveats
                      </h3>
                      <ul className="list-disc pl-4 space-y-1 text-[#875000]">
                        {exp.limitations.map((l) => (
                          <li key={l}>{l}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {exp.outlier_dates && exp.outlier_dates.length > 0 && (
                    <div>
                      <h3 className="font-semibold text-[#102A33] mb-1.5">Flagged outlier dates</h3>
                      <div className="flex flex-wrap gap-1.5">
                        {exp.outlier_dates.map((d) => (
                          <Badge key={d} tone="amber">
                            {formatDate(d)}
                          </Badge>
                        ))}
                      </div>
                    </div>
                  )}

                  {exp.backtest_comparison && exp.backtest_comparison.length > 0 && (
                    <div>
                      <h3 className="font-semibold text-[#102A33] mb-2">
                        Rolling-origin backtest comparison
                      </h3>
                      <div className="overflow-x-auto rounded-lg border border-[#D5E0DD]">
                        <table className="w-full text-left border-collapse tabular-nums">
                          <thead className="bg-[#EDF3F1] text-[#25434D]">
                            <tr>
                              <th className="px-2.5 py-2 font-semibold">Model</th>
                              <th className="px-2.5 py-2 font-semibold text-right">MAE</th>
                              <th className="px-2.5 py-2 font-semibold text-right">WAPE</th>
                              <th className="px-2.5 py-2 font-semibold text-right">Bias</th>
                              <th className="px-2.5 py-2 font-semibold text-right">Cov.</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-[#EDF3F1]">
                            {exp.backtest_comparison.map((m) => (
                              <tr key={`${m.model_name}-${m.horizon_days}`}>
                                <td className="px-2.5 py-2 font-medium text-[#102A33]">
                                  {m.model_name}
                                  {m.is_winner && (
                                    <Badge tone="teal" className="ml-1.5">
                                      Winner
                                    </Badge>
                                  )}
                                </td>
                                <td className="px-2.5 py-2 text-right">{m.mae.toFixed(2)}</td>
                                <td className="px-2.5 py-2 text-right">{formatWape(m.wape)}</td>
                                <td className="px-2.5 py-2 text-right">
                                  {m.signed_bias >= 0 ? '+' : ''}
                                  {m.signed_bias.toFixed(2)}
                                </td>
                                <td className="px-2.5 py-2 text-right">
                                  {m.interval_coverage !== null
                                    ? formatPercent(m.interval_coverage)
                                    : '—'}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )}
                </div>
              </DialogContent>
            </Dialog>
          </div>
        </div>
      </div>

      {/* Recommended Next Action Callout */}
      {(() => {
        const isExpedite = rep.status_flag === 'expedite_or_transfer' || Boolean(rep.earliest_shortfall_date);
        const isMissingCost = rep.status_flag === 'blocked_missing_cost';
        const needsOrder = Number(rep.recommended_order_qty ?? 0) > 0;
        const toneClass = isExpedite || isMissingCost
          ? 'border-[#F1BCC2] bg-[#FCECEF]/70 text-[#B32635]'
          : needsOrder
            ? 'border-[#B2DDD6] bg-[#E6F4F2]/70 text-[#00554B]'
            : 'border-[#D5E0DD] bg-[#FAFDFC] text-[#25434D]';
        return (
          <div
            className={`rounded-xl border p-4 flex flex-wrap items-center justify-between gap-3 text-xs ${toneClass}`}
          >
            <div className="flex items-start gap-2.5 min-w-0">
              {isExpedite || isMissingCost ? (
                <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" />
              ) : (
                <CheckCircle2 className="h-4 w-4 shrink-0 mt-0.5 text-[#006C60]" />
              )}
              <div className="space-y-0.5">
                <div className="font-semibold text-sm text-[#102A33]">
                  {isMissingCost
                    ? 'Action required: Add supplier unit cost before ordering'
                    : isExpedite
                      ? `Expedite or transfer needed — projected shortfall ${
                          rep.earliest_shortfall_date ? formatDate(rep.earliest_shortfall_date) : 'inside lead time'
                        }`
                      : needsOrder
                        ? `Recommended replenishment: ${formatQty(
                            rep.recommended_order_qty,
                            rep.purchase_unit,
                            data.currency
                          )}`
                        : 'Stock adequately covers protection period'}
                </div>
                <p className="text-[#25434D]">
                  {isMissingCost
                    ? 'Missing unit_cost_minor blocks constrained budget optimization and purchase approval.'
                    : isExpedite
                      ? `${formatQty(rep.uncovered_units, rep.base_unit, data.currency)} uncovered before PO arrival.${
                          rep.latest_feasible_order_date
                            ? ` Latest feasible order date: ${formatDate(rep.latest_feasible_order_date)}.`
                            : ''
                        }`
                      : needsOrder
                        ? `Estimated line spend ${formatMoneyMinor(rep.line_cost_minor, data.currency)}${
                            rep.latest_feasible_order_date
                              ? ` · Place order by ${formatDate(rep.latest_feasible_order_date)}.`
                              : '.'
                          }`
                        : 'No immediate purchase order required under current demand and scheduled receipts.'}
                </p>
              </div>
            </div>

            <Link
              to={`${prefix}/planner`}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[#BACBC6] bg-white px-3 py-1.5 text-xs font-medium text-[#102A33] hover:bg-[#EDF3F1] shrink-0 transition-colors"
            >
              Review in Purchase Planner
              <ArrowRight className="h-3.5 w-3.5" />
            </Link>
          </div>
        );
      })()}

      {/* Forecast & Actual Sales Chart */}
      <Card>
        <CardHeader
          title="Actual Sales & Demand Forecast (P10 / P50 / P90)"
          description="Vertical cutoff marks the last observed business date. Green dots indicate scheduled PO receipts."
        />
        <div className="p-4 sm:p-5">
          <ForecastChart
            history={data.history}
            forecast={data.forecast}
            dailyLedger={data.daily_ledger}
            cutoffDate={data.cutoff_date}
            confidenceLevel={exp.confidence_level}
            historyDays={exp.history_days}
            baseUnit={rep.base_unit}
            currency={data.currency}
          />
        </div>
      </Card>

      {/* Pack / MOQ & Replenishment Math Breakdown */}
      <Card>
        <CardHeader
          title="Replenishment, Pack & MOQ Breakdown"
          description="Protection period H = Lead Time (L) + Review Interval (R)"
          actions={
            <span className="inline-flex items-center gap-1.5 text-xs font-medium text-[#006C60]">
              <PackageCheck className="h-4 w-4" />
              {rep.lead_time_days !== undefined && rep.review_interval_days !== undefined
                ? `L=${rep.lead_time_days}d + R=${rep.review_interval_days}d (${rep.calendar_type ?? 'calendar_days'})`
                : `Horizon ${data.horizon_days}d`}
            </span>
          }
        />
        <div className="p-4 sm:p-5 grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-4 text-xs tabular-nums">
          <div>
            <span className="text-[#415B63] block">Available stock</span>
            <strong className="text-sm text-[#102A33]">
              {formatQty(rep.available_stock, rep.base_unit, data.currency)}
            </strong>
          </div>
          <div>
            <span className="text-[#415B63] block">Eligible inbound (1..H)</span>
            <strong className="text-sm text-[#006C60]">
              +{formatQty(rep.eligible_inbound, rep.base_unit, data.currency)}
            </strong>
          </div>
          <div>
            <span className="text-[#415B63] block">Later inbound (&gt; H)</span>
            <strong className="text-sm text-[#415B63]">
              {formatQty(rep.later_inbound, rep.base_unit, data.currency)}
            </strong>
          </div>
          <div>
            <span className="text-[#415B63] block">Expected demand (H)</span>
            <strong className="text-sm text-[#102A33]">
              {formatQty(rep.expected_demand_h, rep.base_unit, data.currency)}
            </strong>
          </div>
          <div>
            <span className="text-[#415B63] block">Safety stock + Target</span>
            <strong className="text-sm text-[#102A33]">
              {formatQty(rep.safety_stock_used, undefined, data.currency)} /{' '}
              {formatQty(rep.target_stock, rep.base_unit, data.currency)}
            </strong>
          </div>
          <div>
            <span className="text-[#415B63] block">Raw need (purchase unit)</span>
            <strong className="text-sm text-[#102A33]">
              {formatQty(rep.raw_need_purchase ?? rep.raw_need_base, rep.purchase_unit, data.currency)}
            </strong>
          </div>
          <div>
            <span className="text-[#415B63] block">MOQ &amp; Pack size</span>
            <strong className="text-sm text-[#102A33]">
              MOQ {formatQty(rep.moq_units, undefined, data.currency)} · Pack{' '}
              {formatQty(rep.pack_size_units, undefined, data.currency)}
            </strong>
          </div>
          <div>
            <span className="text-[#415B63] block">Recommended order</span>
            <strong className="text-sm text-[#006C60]">
              {formatQty(rep.recommended_order_qty, rep.purchase_unit, data.currency)}
              {rep.packs_ordered !== undefined ? ` (${rep.packs_ordered} packs)` : ''}
            </strong>
          </div>
          <div>
            <span className="text-[#415B63] block">Unit cost / Line cost</span>
            <strong className="text-sm text-[#102A33] whitespace-nowrap">
              {formatMoneyMinor(rep.unit_cost_minor, data.currency)} /{' '}
              {formatMoneyMinor(rep.line_cost_minor, data.currency)}
            </strong>
          </div>
          <div>
            <span className="text-[#415B63] block">Shortfall / Latest order</span>
            <strong
              className={`text-sm ${rep.earliest_shortfall_date ? 'text-[#B32635]' : 'text-[#102A33]'}`}
            >
              {rep.earliest_shortfall_date
                ? `${formatDate(rep.earliest_shortfall_date)} (${formatQty(
                    rep.uncovered_units,
                    undefined,
                    data.currency
                  )} short)`
                : 'No shortfall in H'}
            </strong>
            {rep.latest_feasible_order_date && (
              <div className="text-[11px] text-[#415B63]">
                Order by {formatDate(rep.latest_feasible_order_date)}
              </div>
            )}
          </div>
        </div>
      </Card>

      {/* Daily Closing Stock Projection Ledger */}
      <Card>
        <CardHeader
          title="Daily Closing Stock Projection Ledger"
          description="Receipts scheduled for day d arrive before day d demand is consumed. Negative closing stock flags uncovered demand."
        />
        <div className="overflow-x-auto max-h-96">
          <table className="w-full text-left text-xs border-collapse tabular-nums">
            <thead className="sticky top-0 bg-[#EDF3F1] text-[#25434D] border-b border-[#D5E0DD]">
              <tr>
                <th className="px-4 py-2.5 font-semibold">Day</th>
                <th className="px-3 py-2.5 font-semibold">Calendar Date</th>
                <th className="px-3 py-2.5 font-semibold text-right">Opening Stock</th>
                <th className="px-3 py-2.5 font-semibold text-right">Receipts Arriving</th>
                <th className="px-3 py-2.5 font-semibold text-right">Projected Demand</th>
                <th className="px-3 py-2.5 font-semibold text-right">Closing Stock</th>
                <th className="px-4 py-2.5 font-semibold text-right">Unmet Demand</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#EDF3F1]">
              {data.daily_ledger.map((row) => {
                const isShort = Number(row.closing_stock) < 0 || Number(row.unmet_demand) > 0;
                return (
                  <tr
                    key={`${row.day_index}-${row.date}`}
                    className={isShort ? 'bg-[#FCECEF]/50' : 'hover:bg-[#F5F8F7]'}
                  >
                    <td className="px-4 py-2 font-medium text-[#415B63]">Day {row.day_index}</td>
                    <td className="px-3 py-2 font-medium text-[#102A33] whitespace-nowrap">
                      {formatDate(row.date)}
                    </td>
                    <td className="px-3 py-2 text-right">
                      {formatQty(row.opening_stock, undefined, data.currency)}
                    </td>
                    <td className="px-3 py-2 text-right text-[#006C60] font-medium">
                      {Number(row.receipts_arriving) > 0
                        ? `+${formatQty(row.receipts_arriving, undefined, data.currency)}`
                        : '0'}
                    </td>
                    <td className="px-3 py-2 text-right">
                      {formatQty(row.demand, undefined, data.currency)}
                    </td>
                    <td
                      className={`px-3 py-2 text-right font-semibold ${
                        Number(row.closing_stock) < 0 ? 'text-[#B32635]' : 'text-[#102A33]'
                      }`}
                    >
                      {formatQty(row.closing_stock, undefined, data.currency)}
                    </td>
                    <td
                      className={`px-4 py-2 text-right font-semibold ${
                        Number(row.unmet_demand) > 0 ? 'text-[#B32635]' : 'text-[#415B63]'
                      }`}
                    >
                      {formatQty(row.unmet_demand, undefined, data.currency)}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Card>

      {/* Audit History */}
      <Card>
        <CardHeader
          title="SKU Audit History"
          description="Immutable record of forecast runs, snapshot updates, and manual edits"
          actions={<History className="h-4 w-4 text-[#415B63]" />}
        />
        <div className="divide-y divide-[#EDF3F1]">
          {data.audit_history.length === 0 ? (
            <div className="p-4 text-xs text-[#415B63]">No SKU audit entries yet.</div>
          ) : (
            data.audit_history.map((entry, idx) => (
              <div
                key={`${entry.created_at}-${idx}`}
                className="px-4 py-3 flex flex-wrap items-center justify-between gap-2 text-xs"
              >
                <div>
                  <span className="font-semibold text-[#102A33]">{entry.action}</span>{' '}
                  <span className="text-[#415B63]">by {entry.actor}</span>
                  <div className="text-[#25434D] mt-0.5">{entry.detail}</div>
                </div>
                <span className="text-[#415B63] tabular-nums whitespace-nowrap">
                  {formatDateTime(entry.created_at)}
                </span>
              </div>
            ))
          )}
        </div>
      </Card>
    </div>
  );
}
