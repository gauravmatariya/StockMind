import React, { useState } from 'react';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Clock, Plus, RefreshCw, Truck } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { apiFetch } from '../lib/api';
import { formatDate, formatMoneyMinor, formatQty, parseMajorToMinor } from '../lib/format';
import type { SuppliersResponse } from '../types/api';
import { Badge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { Card, CardHeader } from '../components/ui/Card';
import { EmptyState, ErrorBanner } from '../components/ui/DataState';
import { Dialog, DialogContent, DialogTrigger } from '../components/ui/Dialog';
import { Input, Label, Select } from '../components/ui/Select';
import { PageSkeleton } from '../components/ui/Skeleton';
import { useToast } from '../components/ui/Toast';

export function SuppliersPage({ isSampleMode = false }: { isSampleMode?: boolean }) {
  const { role, activeWorkspace } = useAuth();
  const queryClient = useQueryClient();
  const { toast } = useToast();

  const endpoint = isSampleMode ? '/api/v1/sample/suppliers' : '/api/v1/suppliers';
  const canEdit = !isSampleMode && (role === 'owner' || role === 'planner');
  const defaultCurrency = activeWorkspace?.currency ?? 'INR';

  const [expandedCode, setExpandedCode] = useState<string | null>(null);
  const [modalOpen, setModalOpen] = useState(false);

  const [supCode, setSupCode] = useState('');
  const [supName, setSupName] = useState('');
  const [leadDays, setLeadDays] = useState('7');
  const [calendarType, setCalendarType] = useState('calendar_days');
  const [minOrderMajor, setMinOrderMajor] = useState('0');
  const [landedChargeMajor, setLandedChargeMajor] = useState('0');
  const [createErr, setCreateErr] = useState<unknown>(null);

  const suppliersQuery = useQuery<SuppliersResponse, Error>({
    queryKey: ['suppliers', isSampleMode ? 'sample' : 'live'],
    queryFn: () =>
      apiFetch<SuppliersResponse>(endpoint, {
        skipAuth: isSampleMode,
      }),
    placeholderData: keepPreviousData,
  });

  const createSupplier = useMutation({
    mutationFn: () =>
      apiFetch('/api/v1/suppliers', {
        method: 'POST',
        body: JSON.stringify({
          supplier_code: supCode.trim().toUpperCase(),
          supplier_name: supName.trim(),
          currency: defaultCurrency,
          contractual_lead_time_days: Number(leadDays) || 7,
          calendar_type: calendarType,
          min_order_value_minor: parseMajorToMinor(minOrderMajor) ?? 0,
          landed_charge_minor: parseMajorToMinor(landedChargeMajor) ?? 0,
        }),
      }),
    onSuccess: () => {
      setCreateErr(null);
      setModalOpen(false);
      toast({
        title: 'Supplier added',
        description: `${supName.trim()} (${supCode.trim().toUpperCase()}) saved.`,
        tone: 'teal',
      });
      setSupCode('');
      setSupName('');
      void queryClient.invalidateQueries({ queryKey: ['suppliers'] });
    },
    onError: (err) => setCreateErr(err),
  });

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    createSupplier.mutate();
  };

  if (suppliersQuery.isLoading) {
    return <PageSkeleton rows={5} />;
  }

  if (suppliersQuery.isError) {
    return (
      <div className="space-y-4">
        <h1 className="text-xl font-semibold text-[#102A33]">Suppliers &amp; Lead Times</h1>
        <ErrorBanner error={suppliersQuery.error} onRetry={() => suppliersQuery.refetch()} />
      </div>
    );
  }

  const suppliers = suppliersQuery.data?.suppliers ?? [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-xl sm:text-2xl font-semibold tracking-tight text-[#102A33]">
            Suppliers, Units &amp; Lead-Time Performance
          </h1>
          <p className="mt-1 text-xs sm:text-sm text-[#415B63]">
            Catalog mappings, unit conversions, minimum spend thresholds, cost history, and
            contractual vs observed lead times.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() => suppliersQuery.refetch()}
            loading={suppliersQuery.isFetching}
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </Button>
          {canEdit && (
            <Dialog open={modalOpen} onOpenChange={setModalOpen}>
              <DialogTrigger asChild>
                <Button size="sm">
                  <Plus className="h-4 w-4" />
                  Add supplier
                </Button>
              </DialogTrigger>
              <DialogContent
                title="Add supplier"
                description={`Currency locked to workspace (${defaultCurrency})`}
              >
                {Boolean(createErr) && (
                  <div className="mb-3">
                    <ErrorBanner error={createErr} title="Could not create supplier" />
                  </div>
                )}
                <form onSubmit={handleSubmit} className="space-y-3.5">
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div>
                      <Label htmlFor="sup-code">Supplier code</Label>
                      <Input
                        id="sup-code"
                        required
                        placeholder="SUP-NILGIRI"
                        value={supCode}
                        onChange={(e) => setSupCode(e.target.value)}
                      />
                    </div>
                    <div>
                      <Label htmlFor="sup-name">Supplier name</Label>
                      <Input
                        id="sup-name"
                        required
                        placeholder="Nilgiri Tea Co."
                        value={supName}
                        onChange={(e) => setSupName(e.target.value)}
                      />
                    </div>
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div>
                      <Label htmlFor="sup-lead">Contractual lead time (days)</Label>
                      <Input
                        id="sup-lead"
                        type="number"
                        min={1}
                        required
                        value={leadDays}
                        onChange={(e) => setLeadDays(e.target.value)}
                      />
                    </div>
                    <div>
                      <Label>Calendar type</Label>
                      <Select
                        ariaLabel="Calendar type"
                        value={calendarType}
                        onValueChange={setCalendarType}
                        options={[
                          { value: 'calendar_days', label: 'Calendar days' },
                          { value: 'working_days', label: 'Working days' },
                        ]}
                        className="w-full"
                      />
                    </div>
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div>
                      <Label htmlFor="sup-mov">Min order value ({defaultCurrency})</Label>
                      <Input
                        id="sup-mov"
                        type="number"
                        min={0}
                        step="0.01"
                        value={minOrderMajor}
                        onChange={(e) => setMinOrderMajor(e.target.value)}
                      />
                    </div>
                    <div>
                      <Label htmlFor="sup-landed">Order landed charge ({defaultCurrency})</Label>
                      <Input
                        id="sup-landed"
                        type="number"
                        min={0}
                        step="0.01"
                        value={landedChargeMajor}
                        onChange={(e) => setLandedChargeMajor(e.target.value)}
                      />
                    </div>
                  </div>
                  <div className="pt-2 flex justify-end gap-2">
                    <Button variant="outline" onClick={() => setModalOpen(false)}>
                      Cancel
                    </Button>
                    <Button type="submit" loading={createSupplier.isPending}>
                      Save supplier
                    </Button>
                  </div>
                </form>
              </DialogContent>
            </Dialog>
          )}
        </div>
      </div>

      {suppliers.length === 0 ? (
        <EmptyState
          title="No suppliers configured yet"
          description="Import your products & suppliers file in Imports & Sync, or add a supplier directly."
          icon={<Truck className="h-5 w-5" />}
        />
      ) : (
        <div className="space-y-4">
          {suppliers.map((sup) => {
            const isExpanded = expandedCode === sup.supplier_code;
            const delayDelta =
              sup.observed_delay_days !== null && sup.observed_delay_days !== undefined
                ? sup.observed_delay_days
                : sup.observed_avg_lead_time_days !== null &&
                    sup.observed_avg_lead_time_days !== undefined
                  ? sup.observed_avg_lead_time_days - sup.contractual_lead_time_days
                  : null;

            return (
              <Card key={sup.supplier_code}>
                <CardHeader
                  title={
                    <div className="flex flex-wrap items-center gap-2">
                      <span>{sup.supplier_name}</span>
                      <Badge tone="neutral">{sup.supplier_code}</Badge>
                      {delayDelta !== null && delayDelta > 0.5 && (
                        <Badge tone="amber">
                          <Clock className="h-3 w-3" />+{delayDelta.toFixed(1)}d observed delay
                        </Badge>
                      )}
                    </div>
                  }
                  description={`${sup.sku_count} catalog SKUs · ${
                    sup.calendar_type === 'working_days' ? 'Working days' : 'Calendar days'
                  } · Currency ${sup.currency}`}
                  actions={
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => setExpandedCode(isExpanded ? null : sup.supplier_code)}
                    >
                      {isExpanded ? 'Hide catalog & costs' : 'Inspect catalog & costs'}
                    </Button>
                  }
                />

                <div className="px-4 py-3.5 sm:px-5 grid grid-cols-2 sm:grid-cols-4 gap-4 text-xs tabular-nums">
                  <div>
                    <span className="text-[#415B63] block">Contractual lead time</span>
                    <strong className="text-sm text-[#102A33]">
                      {sup.contractual_lead_time_days} days
                    </strong>
                  </div>
                  <div>
                    <span className="text-[#415B63] block">Observed avg lead time</span>
                    <strong className="text-sm text-[#102A33]">
                      {sup.observed_avg_lead_time_days !== null &&
                      sup.observed_avg_lead_time_days !== undefined
                        ? `${sup.observed_avg_lead_time_days.toFixed(1)} days`
                        : 'No receipts recorded'}
                    </strong>
                  </div>
                  <div>
                    <span className="text-[#415B63] block">Min order spend</span>
                    <strong className="text-sm text-[#102A33] whitespace-nowrap">
                      {formatMoneyMinor(sup.min_order_value_minor, sup.currency)}
                    </strong>
                  </div>
                  <div>
                    <span className="text-[#415B63] block">Fixed landed charge</span>
                    <strong className="text-sm text-[#102A33] whitespace-nowrap">
                      {formatMoneyMinor(sup.landed_charge_minor, sup.currency)}
                    </strong>
                  </div>
                </div>

                {isExpanded && (
                  <div className="border-t border-[#EDF3F1] p-4 sm:p-5 bg-[#FAFDFC] space-y-5">
                    <div>
                      <h3 className="text-xs font-semibold text-[#102A33] mb-2">
                        Catalog Mappings, Units, MOQ &amp; Pack Sizes
                      </h3>
                      {sup.catalog_mappings && sup.catalog_mappings.length > 0 ? (
                        <div className="overflow-x-auto rounded-lg border border-[#D5E0DD] bg-white">
                          <table className="w-full text-left text-xs border-collapse tabular-nums">
                            <thead className="bg-[#EDF3F1] text-[#25434D]">
                              <tr>
                                <th className="px-3 py-2 font-semibold">SKU</th>
                                <th className="px-3 py-2 font-semibold">Unit Conversion</th>
                                <th className="px-3 py-2 font-semibold text-right">MOQ</th>
                                <th className="px-3 py-2 font-semibold text-right">Pack Size</th>
                                <th className="px-3 py-2 font-semibold text-right">Unit Cost</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-[#EDF3F1]">
                              {sup.catalog_mappings.map((m) => (
                                <tr key={m.sku}>
                                  <td className="px-3 py-2 font-medium text-[#102A33]">
                                    {m.sku}
                                    {m.product_name && (
                                      <span className="ml-2 font-normal text-[#415B63]">
                                        {m.product_name}
                                      </span>
                                    )}
                                  </td>
                                  <td className="px-3 py-2 text-[#25434D]">
                                    1 {m.purchase_unit} = {m.unit_conversion_factor} {m.base_unit}
                                  </td>
                                  <td className="px-3 py-2 text-right">
                                    {formatQty(m.moq_units, m.purchase_unit, m.currency)}
                                  </td>
                                  <td className="px-3 py-2 text-right">
                                    {formatQty(m.pack_size_units, m.purchase_unit, m.currency)}
                                  </td>
                                  <td className="px-3 py-2 text-right font-semibold whitespace-nowrap">
                                    {formatMoneyMinor(m.unit_cost_minor, m.currency)}
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      ) : (
                        <p className="text-xs text-[#415B63]">
                          No SKU catalog mappings attached to this supplier response.
                        </p>
                      )}
                    </div>

                    {sup.cost_history && sup.cost_history.length > 0 && (
                      <div>
                        <h3 className="text-xs font-semibold text-[#102A33] mb-2">
                          Purchase Cost History
                        </h3>
                        <div className="overflow-x-auto rounded-lg border border-[#D5E0DD] bg-white">
                          <table className="w-full text-left text-xs border-collapse tabular-nums">
                            <thead className="bg-[#EDF3F1] text-[#25434D]">
                              <tr>
                                <th className="px-3 py-2 font-semibold">SKU</th>
                                <th className="px-3 py-2 font-semibold">Effective Date</th>
                                <th className="px-3 py-2 font-semibold text-right">Previous Cost</th>
                                <th className="px-3 py-2 font-semibold text-right">Current Cost</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-[#EDF3F1]">
                              {sup.cost_history.map((c, idx) => (
                                <tr key={`${c.sku}-${c.effective_date}-${idx}`}>
                                  <td className="px-3 py-2 font-medium text-[#102A33]">{c.sku}</td>
                                  <td className="px-3 py-2 whitespace-nowrap">
                                    {formatDate(c.effective_date)}
                                  </td>
                                  <td className="px-3 py-2 text-right text-[#415B63] whitespace-nowrap">
                                    {c.previous_cost_minor !== null &&
                                    c.previous_cost_minor !== undefined
                                      ? formatMoneyMinor(c.previous_cost_minor, c.currency)
                                      : '—'}
                                  </td>
                                  <td className="px-3 py-2 text-right font-semibold whitespace-nowrap">
                                    {formatMoneyMinor(c.unit_cost_minor, c.currency)}
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </Card>
            );
          })}
        </div>
      )}
    </div>
  );
}
