import { useEffect, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { AlertCircle, ArrowUpDown, ChevronLeft, ChevronRight, Search, Upload } from 'lucide-react';
import { apiFetch, buildQueryString } from '../lib/api';
import {
  cn,
  formatDate,
  formatDateTime,
  formatMoneyMinor,
  formatNumber,
  formatQty,
} from '../lib/format';
import type { InventoryResponse } from '../types/api';
import { Badge, StatusFlagBadge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { Card } from '../components/ui/Card';
import { EmptyState, ErrorBanner } from '../components/ui/DataState';
import { Input, Label, Select } from '../components/ui/Select';
import { PageSkeleton } from '../components/ui/Skeleton';

const STATUS_CHIPS = [
  { value: '', label: 'All SKUs' },
  { value: 'expedite_or_transfer', label: 'Expedite / Transfer' },
  { value: 'blocked_missing_cost', label: 'Missing Cost' },
  { value: 'deferred', label: 'Deferred' },
  { value: 'ok', label: 'Funded / OK' },
];

export function InventoryPage({ isSampleMode = false }: { isSampleMode?: boolean }) {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const prefix = isSampleMode ? '/sample' : '';
  const endpointBase = isSampleMode ? '/api/v1/sample/inventory' : '/api/v1/inventory';

  const [searchInput, setSearchInput] = useState(() => searchParams.get('search') ?? '');
  const [search, setSearch] = useState(() => searchParams.get('search') ?? '');
  const [locationCode, setLocationCode] = useState(() => searchParams.get('location_code') ?? '');
  const [supplierCode, setSupplierCode] = useState(() => searchParams.get('supplier_code') ?? '');
  const [category, setCategory] = useState(() => searchParams.get('category') ?? '');
  const [status, setStatus] = useState(() => searchParams.get('status') ?? '');
  const [sortBy, setSortBy] = useState('days_to_shortage');
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('asc');
  const [page, setPage] = useState(1);
  const pageSize = 25;

  useEffect(() => {
    const qSearch = searchParams.get('search');
    const qStatus = searchParams.get('status');
    const qLoc = searchParams.get('location_code');
    const qSup = searchParams.get('supplier_code');
    const qCat = searchParams.get('category');
    if (qSearch !== null) {
      setSearchInput(qSearch);
      setSearch(qSearch);
    }
    if (qStatus !== null) setStatus(qStatus);
    if (qLoc !== null) setLocationCode(qLoc);
    if (qSup !== null) setSupplierCode(qSup);
    if (qCat !== null) setCategory(qCat);
    setPage(1);
  }, [searchParams]);

  useEffect(() => {
    const id = window.setTimeout(() => {
      setSearch(searchInput.trim());
      setPage(1);
    }, 250);
    return () => window.clearTimeout(id);
  }, [searchInput]);

  const queryStr = buildQueryString({
    search,
    location_code: locationCode,
    supplier_code: supplierCode,
    category,
    status,
    sort_by: sortBy,
    sort_dir: sortDir,
    page,
    page_size: pageSize,
  });

  const inventoryQuery = useQuery<InventoryResponse, Error>({
    queryKey: ['inventory', isSampleMode ? 'sample' : 'live', queryStr],
    queryFn: () =>
      apiFetch<InventoryResponse>(`${endpointBase}${queryStr}`, {
        skipAuth: isSampleMode,
      }),
    placeholderData: keepPreviousData,
  });

  const toggleSort = (col: string) => {
    if (sortBy === col) {
      setSortDir((d) => (d === 'asc' ? 'desc' : 'asc'));
    } else {
      setSortBy(col);
      setSortDir('asc');
    }
    setPage(1);
  };

  if (inventoryQuery.isLoading) {
    return <PageSkeleton rows={8} />;
  }

  if (inventoryQuery.isError) {
    return (
      <div className="space-y-4">
        <h1 className="text-xl font-semibold text-[#102A33]">Inventory Ledger</h1>
        <ErrorBanner error={inventoryQuery.error} onRetry={() => inventoryQuery.refetch()} />
      </div>
    );
  }

  const data = inventoryQuery.data;
  if (!data) return null;

  const totalPages = Math.max(1, Math.ceil(data.total / data.page_size));

  // Extract distinct filter values from current page + keep active values selectable
  const locValues = Array.from(
    new Set([locationCode, ...data.items.map((i) => i.location_code)].filter(Boolean))
  ).sort();
  const supMap = new Map<string, string>();
  data.items.forEach((i) => {
    if (i.supplier_code) supMap.set(i.supplier_code, i.supplier_name || i.supplier_code);
  });
  const catValues = Array.from(
    new Set([category, ...data.items.map((i) => i.category)].filter(Boolean))
  ).sort();

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-xl sm:text-2xl font-semibold tracking-tight text-[#102A33]">
            Inventory &amp; Stock Cover
          </h1>
          <p className="mt-1 text-xs sm:text-sm text-[#415B63] tabular-nums">
            As of <strong className="text-[#102A33]">{formatDate(data.as_of_date)}</strong> ·{' '}
            {formatNumber(data.total, 0, data.currency)} SKU-location rows · Currency{' '}
            {data.currency}
          </p>
        </div>
        {!isSampleMode && (
          <Button variant="outline" size="sm" onClick={() => navigate('/imports')}>
            <Upload className="h-3.5 w-3.5" />
            Import Snapshot
          </Button>
        )}
      </div>

      {/* Filter & Search Bar */}
      <Card className="p-4">
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-6 gap-3 items-end">
          <div className="lg:col-span-2">
            <Label htmlFor="inv-search">Search SKU or product name</Label>
            <div className="relative">
              <Search
                className="h-4 w-4 text-[#5B747C] absolute left-3 top-2.5 pointer-events-none"
                aria-hidden="true"
              />
              <Input
                id="inv-search"
                placeholder="Search SKU, name..."
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
                className="pl-9"
              />
            </div>
          </div>

          <div>
            <Label>Location</Label>
            <Select
              ariaLabel="Filter by location"
              value={locationCode}
              onValueChange={(v) => {
                setLocationCode(v);
                setPage(1);
              }}
              options={[
                { value: '', label: 'All locations' },
                ...locValues.map((v) => ({ value: v, label: v })),
              ]}
              className="w-full"
            />
          </div>

          <div>
            <Label>Supplier</Label>
            <Select
              ariaLabel="Filter by supplier"
              value={supplierCode}
              onValueChange={(v) => {
                setSupplierCode(v);
                setPage(1);
              }}
              options={[
                { value: '', label: 'All suppliers' },
                ...Array.from(supMap.entries()).map(([code, name]) => ({
                  value: code,
                  label: name,
                })),
              ]}
              className="w-full"
            />
          </div>

          <div>
            <Label>Category</Label>
            <Select
              ariaLabel="Filter by category"
              value={category}
              onValueChange={(v) => {
                setCategory(v);
                setPage(1);
              }}
              options={[
                { value: '', label: 'All categories' },
                ...catValues.map((v) => ({ value: v, label: v })),
              ]}
              className="w-full"
            />
          </div>

          <div>
            <Label>Status</Label>
            <Select
              ariaLabel="Filter by status"
              value={status}
              onValueChange={(v) => {
                setStatus(v);
                setPage(1);
              }}
              options={[
                { value: '', label: 'All statuses' },
                { value: 'expedite_or_transfer', label: 'Expedite / Transfer' },
                { value: 'blocked_missing_cost', label: 'Missing Cost' },
                { value: 'deferred', label: 'Deferred' },
                { value: 'ok', label: 'Funded / OK' },
                { value: 'zero_need', label: 'Covered' },
              ]}
              className="w-full"
            />
          </div>
        </div>

        <div className="mt-3 pt-3 border-t border-[#EDF3F1] flex flex-wrap items-center gap-1.5">
          {STATUS_CHIPS.map((chip) => {
            const active = status === chip.value;
            return (
              <button
                key={chip.value || 'all'}
                type="button"
                onClick={() => {
                  setStatus(chip.value);
                  setPage(1);
                }}
                className={cn(
                  'rounded-full border px-2.5 py-1 text-[11px] font-medium transition-colors cursor-pointer',
                  active
                    ? 'bg-[#102A33] text-white border-[#102A33]'
                    : 'bg-[#FAFDFC] text-[#25434D] border-[#D5E0DD] hover:bg-[#EDF3F1]'
                )}
              >
                {chip.label}
              </button>
            );
          })}
          {inventoryQuery.isFetching && (
            <span className="ml-auto text-[11px] text-[#006C60] font-medium">Updating…</span>
          )}
        </div>
      </Card>

      {data.items.length === 0 ? (
        <EmptyState
          title="No matching inventory items"
          description={
            search || locationCode || supplierCode || category || status
              ? 'Try clearing one or more filters to inspect all stocked SKUs.'
              : 'Import your products and stock snapshot CSV/XLSX to view SKU-level replenishment projections.'
          }
          action={
            search || locationCode || supplierCode || category || status ? (
              <Button
                variant="outline"
                onClick={() => {
                  setSearchInput('');
                  setSearch('');
                  setLocationCode('');
                  setSupplierCode('');
                  setCategory('');
                  setStatus('');
                }}
              >
                Reset filters
              </Button>
            ) : !isSampleMode ? (
              <Button onClick={() => navigate('/imports')}>Go to Imports</Button>
            ) : undefined
          }
        />
      ) : (
        <Card>
          {/* Desktop Data Table */}
          <div className="hidden md:block overflow-x-auto">
            <table className="w-full text-left text-xs border-collapse tabular-nums">
              <thead className="bg-[#EDF3F1] text-[#25434D] border-b border-[#D5E0DD]">
                <tr>
                  <th className="px-4 py-2.5 font-semibold">
                    <button
                      type="button"
                      onClick={() => toggleSort('sku')}
                      className="inline-flex items-center gap-1 cursor-pointer hover:text-[#102A33]"
                    >
                      SKU / Product <ArrowUpDown className="h-3 w-3" />
                    </button>
                  </th>
                  <th className="px-3 py-2.5 font-semibold">Location &amp; Supplier</th>
                  <th className="px-3 py-2.5 font-semibold text-right">
                    <button
                      type="button"
                      onClick={() => toggleSort('available_stock')}
                      className="inline-flex items-center gap-1 cursor-pointer hover:text-[#102A33]"
                    >
                      Available <ArrowUpDown className="h-3 w-3" />
                    </button>
                  </th>
                  <th className="px-3 py-2.5 font-semibold text-right">Inbound (Elig / Later)</th>
                  <th className="px-3 py-2.5 font-semibold text-right">
                    <button
                      type="button"
                      onClick={() => toggleSort('stock_cover_days')}
                      className="inline-flex items-center gap-1 cursor-pointer hover:text-[#102A33]"
                    >
                      P50 / Cover <ArrowUpDown className="h-3 w-3" />
                    </button>
                  </th>
                  <th className="px-3 py-2.5 font-semibold text-right">Rec. Order</th>
                  <th className="px-3 py-2.5 font-semibold text-right">Line Cost</th>
                  <th className="px-3 py-2.5 font-semibold">Status &amp; Exceptions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#EDF3F1]">
                {data.items.map((item) => (
                  <tr
                    key={`${item.sku}-${item.location_code}`}
                    onClick={() =>
                      navigate(
                        `${prefix}/inventory/${encodeURIComponent(
                          item.sku
                        )}?location_code=${encodeURIComponent(item.location_code)}`
                      )
                    }
                    className="hover:bg-[#F5F8F7] cursor-pointer transition-colors"
                  >
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-2">
                        <span className="font-semibold text-[#102A33]">{item.sku}</span>
                        {item.is_stale && (
                          <Badge tone="amber">
                            <AlertCircle className="h-3 w-3" />
                            Stale snapshot
                          </Badge>
                        )}
                      </div>
                      <div className="text-[#25434D] truncate max-w-[240px]">
                        {item.product_name}
                      </div>
                      <div className="text-[11px] text-[#415B63]">
                        {item.category} · Base unit: {item.base_unit}
                        {item.as_of_at ? ` · Snap: ${formatDateTime(item.as_of_at)}` : ''}
                      </div>
                    </td>
                    <td className="px-3 py-3">
                      <div className="font-medium text-[#102A33]">{item.location_code}</div>
                      <div className="text-[#415B63]">
                        {item.supplier_name || item.supplier_code || 'Unassigned'}
                      </div>
                    </td>
                    <td className="px-3 py-3 text-right">
                      <div className="font-semibold text-[#102A33]">
                        {formatQty(item.available_stock, undefined, data.currency)}
                      </div>
                      <div className="text-[11px] text-[#415B63]">
                        OH {formatQty(item.physical_on_hand, undefined, data.currency)} · Res{' '}
                        {formatQty(item.reserved_units, undefined, data.currency)}
                      </div>
                    </td>
                    <td className="px-3 py-3 text-right">
                      <div className="text-[#006C60] font-medium">
                        +{formatQty(item.eligible_inbound, undefined, data.currency)}
                      </div>
                      <div className="text-[11px] text-[#415B63]">
                        Later: {formatQty(item.later_inbound, undefined, data.currency)}
                        {item.next_receipt_date ? ` (${formatDate(item.next_receipt_date)})` : ''}
                      </div>
                    </td>
                    <td className="px-3 py-3 text-right">
                      <div className="text-[#102A33]">
                        {item.daily_demand_p50
                          ? `${formatQty(item.daily_demand_p50, undefined, data.currency)}/d`
                          : '—'}
                      </div>
                      <div className="text-[11px] text-[#415B63]">
                        {item.stock_cover_days !== null
                          ? `${item.stock_cover_days.toFixed(1)}d cover`
                          : 'Cover N/A'}
                      </div>
                    </td>
                    <td className="px-3 py-3 text-right font-semibold text-[#102A33]">
                      {formatQty(item.recommended_order_qty, undefined, data.currency)}
                    </td>
                    <td className="px-3 py-3 text-right font-medium text-[#102A33] whitespace-nowrap">
                      {item.unit_cost_minor === null
                        ? 'Cost missing'
                        : formatMoneyMinor(item.line_cost_minor, data.currency)}
                    </td>
                    <td className="px-3 py-3 space-y-1">
                      <StatusFlagBadge status={item.status_flag} />
                      {item.exceptions.length > 0 && (
                        <div className="flex flex-wrap gap-1 pt-0.5">
                          {item.exceptions.map((ex) => (
                            <span
                              key={ex}
                              className="inline-block rounded bg-[#EDF3F1] px-1.5 py-0.5 text-[10px] text-[#25434D]"
                            >
                              {ex}
                            </span>
                          ))}
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {/* Mobile Card List */}
          <div className="md:hidden divide-y divide-[#EDF3F1]">
            {data.items.map((item) => (
              <Link
                key={`${item.sku}-${item.location_code}`}
                to={`${prefix}/inventory/${encodeURIComponent(
                  item.sku
                )}?location_code=${encodeURIComponent(item.location_code)}`}
                className="block p-4 hover:bg-[#F5F8F7] space-y-2.5"
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="text-sm font-semibold text-[#102A33]">{item.sku}</span>
                      {item.is_stale && <Badge tone="amber">Stale</Badge>}
                    </div>
                    <div className="text-xs text-[#415B63] truncate">{item.product_name}</div>
                    <div className="text-[11px] text-[#415B63]">
                      {item.location_code} · {item.supplier_name || 'Unassigned'}
                    </div>
                  </div>
                  <StatusFlagBadge status={item.status_flag} />
                </div>

                <div className="grid grid-cols-3 gap-2 text-xs tabular-nums">
                  <div>
                    <span className="text-[#415B63] block">Available</span>
                    <strong className="text-[#102A33]">
                      {formatQty(item.available_stock, undefined, data.currency)}
                    </strong>
                  </div>
                  <div>
                    <span className="text-[#415B63] block">Cover</span>
                    <strong className="text-[#102A33]">
                      {item.stock_cover_days !== null
                        ? `${item.stock_cover_days.toFixed(1)}d`
                        : '—'}
                    </strong>
                  </div>
                  <div>
                    <span className="text-[#415B63] block">Rec. Order</span>
                    <strong className="text-[#102A33]">
                      {formatQty(item.recommended_order_qty, undefined, data.currency)}
                    </strong>
                  </div>
                </div>

                <div className="flex items-center justify-between text-xs pt-1 border-t border-[#EDF3F1]">
                  <span className="text-[#415B63]">
                    Inbound +{formatQty(item.eligible_inbound, undefined, data.currency)}
                  </span>
                  <span className="font-semibold text-[#102A33] tabular-nums whitespace-nowrap">
                    {item.unit_cost_minor === null
                      ? 'Cost missing'
                      : formatMoneyMinor(item.line_cost_minor, data.currency)}
                  </span>
                </div>
              </Link>
            ))}
          </div>

          {/* Pagination Footer */}
          <div className="px-4 py-3 border-t border-[#EDF3F1] flex flex-wrap items-center justify-between gap-2 text-xs text-[#415B63] tabular-nums">
            <span>
              Page {data.page} of {totalPages} ({formatNumber(data.total, 0, data.currency)} items)
            </span>
            <div className="flex items-center gap-2">
              <Button
                variant="outline"
                size="sm"
                disabled={data.page <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
              >
                <ChevronLeft className="h-3.5 w-3.5" />
                Previous
              </Button>
              <Button
                variant="outline"
                size="sm"
                disabled={data.page >= totalPages}
                onClick={() => setPage((p) => p + 1)}
              >
                Next
                <ChevronRight className="h-3.5 w-3.5" />
              </Button>
            </div>
          </div>
        </Card>
      )}
    </div>
  );
}
