import React, { useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FlaskConical,
  Layers,
  Plus,
  RefreshCw,
  RotateCcw,
  Send,
  ShieldAlert,
  Sparkles,
  XCircle,
} from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { apiDownload, apiFetch, ApiClientError } from '../lib/api';
import {
  cn,
  formatDate,
  formatDateTime,
  formatMoneyMinor,
  formatNumber,
  formatQty,
  parseMajorToMinor,
} from '../lib/format';
import { QUICK_SCENARIO_PRESETS } from '../lib/prompts';
import type {
  ExportCreateResponse,
  PlanLine,
  PlanSummaryItem,
  PurchasePlan,
  ScenarioCompareResponse,
  SuppliersResponse,
} from '../types/api';
import { Badge, PlanStatusBadge, StatusFlagBadge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { Card, CardHeader, KpiCard } from '../components/ui/Card';
import { EmptyState, ErrorBanner } from '../components/ui/DataState';
import { Dialog, DialogContent, DialogTrigger } from '../components/ui/Dialog';
import { AnimatedNumber, StaggerItem } from '../components/ui/Motion';
import { Input, Label, Select } from '../components/ui/Select';
import { PageSkeleton } from '../components/ui/Skeleton';
import { Tabs, TabsList, TabsTrigger } from '../components/ui/Tabs';
import { useToast } from '../components/ui/Toast';

function unwrapPlan(payload: PurchasePlan | { plan: PurchasePlan }): PurchasePlan {
  return 'plan' in payload ? payload.plan : payload;
}

export function PlannerPage({ isSampleMode = false }: { isSampleMode?: boolean }) {
  const { role, canExport, activeWorkspace, me } = useAuth();
  const queryClient = useQueryClient();
  const [searchParams] = useSearchParams();
  const { toast } = useToast();

  const prefix = isSampleMode ? '/sample' : '';
  const canEditLines = !isSampleMode && (role === 'owner' || role === 'planner');
  const canApproveReject = !isSampleMode && (role === 'owner' || role === 'approver');
  const exportAllowed = isSampleMode || canExport;

  // Live plan list + selection
  const [selectedPlanId, setSelectedPlanId] = useState<string>('');
  const [groupBySupplier, setGroupBySupplier] = useState<boolean>(true);
  const [activeTab, setActiveTab] = useState<'funded' | 'deferred' | 'all'>('all');

  // New Plan Modal (Live)
  const [createOpen, setCreateOpen] = useState(false);
  const [newPlanName, setNewPlanName] = useState('Weekly Replenishment Plan');
  const [newBudgetMajor, setNewBudgetMajor] = useState(
    () => searchParams.get('budget') ?? '250000'
  );
  const [newWarehouse, setNewWarehouse] = useState(
    () => searchParams.get('warehouse') ?? ''
  );
  const [newServiceTarget, setNewServiceTarget] = useState(
    () => searchParams.get('service') ?? '0.95'
  );

  // Sample Mode simulation parameters (hydrated from URL prompts when deep-linked)
  const [sampleBudgetMajor, setSampleBudgetMajor] = useState(
    () => searchParams.get('budget') ?? '250000'
  );
  const [sampleWarehouse, setSampleWarehouse] = useState(
    () => searchParams.get('warehouse') ?? ''
  );
  const [sampleServiceTarget, setSampleServiceTarget] = useState(
    () => searchParams.get('service') ?? '0.95'
  );
  const [samplePromoUplift, setSamplePromoUplift] = useState(
    () => searchParams.get('promo') ?? '0'
  );
  const [sampleDelayDays, setSampleDelayDays] = useState(
    () => searchParams.get('delay') ?? '0'
  );
  const [sampleDelayedSupplier, setSampleDelayedSupplier] = useState(
    () => searchParams.get('supplier') ?? ''
  );
  const [pinnedSampleBaseline, setPinnedSampleBaseline] = useState<PurchasePlan | null>(null);

  // Line override modal/inline state
  const [editingLine, setEditingLine] = useState<PlanLine | null>(null);
  const [overrideQtyInput, setOverrideQtyInput] = useState('');
  const [overrideReasonInput, setOverrideReasonInput] = useState('');
  const [overrideValidationErr, setOverrideValidationErr] = useState<string | null>(null);

  // 409 Conflict & action feedback
  const [conflictError, setConflictError] = useState<ApiClientError | null>(null);
  const [actionError, setActionError] = useState<unknown>(null);

  // Scenario editor state
  const [scenarioOpen, setScenarioOpen] = useState(false);
  const [scenName, setScenName] = useState('Constrained stress test');
  const [scenBudgetMajor, setScenBudgetMajor] = useState(
    () => searchParams.get('budget') ?? '180000'
  );
  const [scenServiceTarget, setScenServiceTarget] = useState(
    () => searchParams.get('service') ?? '0.98'
  );
  const [scenPromoPct, setScenPromoPct] = useState(
    () => searchParams.get('promo') ?? '15'
  );
  const [scenDelayDays, setScenDelayDays] = useState(
    () => searchParams.get('delay') ?? '4'
  );
  const [scenDelayedSupplier, setScenDelayedSupplier] = useState(
    () => searchParams.get('supplier') ?? ''
  );
  const [scenarioResult, setScenarioResult] = useState<ScenarioCompareResponse | null>(null);

  useEffect(() => {
    const b = searchParams.get('budget');
    const w = searchParams.get('warehouse');
    const srv = searchParams.get('service');
    const prm = searchParams.get('promo');
    const dly = searchParams.get('delay');
    const sup = searchParams.get('supplier');
    if (isSampleMode) {
      if (b !== null) setSampleBudgetMajor(b);
      if (w !== null) setSampleWarehouse(w);
      if (srv !== null) setSampleServiceTarget(srv);
      if (prm !== null) setSamplePromoUplift(prm);
      if (dly !== null) setSampleDelayDays(dly);
      if (sup !== null) setSampleDelayedSupplier(sup);
    } else {
      if (b !== null) {
        setNewBudgetMajor(b);
        setScenBudgetMajor(b);
      }
      if (w !== null) setNewWarehouse(w);
      if (srv !== null) {
        setNewServiceTarget(srv);
        setScenServiceTarget(srv);
      }
      if (prm !== null) setScenPromoPct(prm);
      if (dly !== null) setScenDelayDays(dly);
      if (sup !== null) setScenDelayedSupplier(sup);
    }
  }, [searchParams, isSampleMode]);

  // Approval / Reject modal
  const [reviewAction, setReviewAction] = useState<'submit' | 'approve' | 'reject' | 'reopen' | null>(
    null
  );
  const [reviewComment, setReviewComment] = useState('');
  const [exportingFmt, setExportingFmt] = useState<string | null>(null);

  // Fetch suppliers for scenario delay selector
  const suppliersQuery = useQuery<SuppliersResponse, Error>({
    queryKey: ['suppliers', isSampleMode ? 'sample' : 'live'],
    queryFn: () =>
      apiFetch<SuppliersResponse>(
        isSampleMode ? '/api/v1/sample/suppliers' : '/api/v1/suppliers',
        { skipAuth: isSampleMode }
      ),
  });

  // Fetch live plans list
  const plansListQuery = useQuery<{ plans?: PlanSummaryItem[] } | PlanSummaryItem[], Error>({
    queryKey: ['plans-list'],
    queryFn: () => apiFetch('/api/v1/plans'),
    enabled: !isSampleMode,
  });

  const planSummaries: PlanSummaryItem[] = useMemo(() => {
    const raw = plansListQuery.data;
    if (!raw) return [];
    if (Array.isArray(raw)) return raw;
    return raw.plans ?? [];
  }, [plansListQuery.data]);

  useEffect(() => {
    if (!isSampleMode && !selectedPlanId && planSummaries.length > 0) {
      setSelectedPlanId(planSummaries[0]!.id);
    }
  }, [isSampleMode, selectedPlanId, planSummaries]);

  // Fetch active live plan
  const activePlanQuery = useQuery<PurchasePlan, Error>({
    queryKey: ['plan-detail', selectedPlanId],
    queryFn: () => apiFetch<PurchasePlan>(`/api/v1/plans/${selectedPlanId}`),
    enabled: !isSampleMode && Boolean(selectedPlanId),
    placeholderData: keepPreviousData,
  });

  // Sample mode live simulator query
  const samplePayload = useMemo(
    () => ({
      budget_inr: Number(sampleBudgetMajor) || 0,
      budget_minor: parseMajorToMinor(sampleBudgetMajor) ?? 0,
      warehouse_code: sampleWarehouse || null,
      service_target: Number(sampleServiceTarget) || 0.95,
      promo_uplift_pct: Number(samplePromoUplift) || 0,
      supplier_delay_days: Number(sampleDelayDays) || 0,
      delayed_supplier_code: sampleDelayedSupplier || null,
    }),
    [
      sampleBudgetMajor,
      sampleWarehouse,
      sampleServiceTarget,
      samplePromoUplift,
      sampleDelayDays,
      sampleDelayedSupplier,
    ]
  );

  const sampleSimQuery = useQuery<PurchasePlan, Error>({
    queryKey: ['sample-planner-sim', samplePayload],
    queryFn: async () => {
      const res = await apiFetch<PurchasePlan | { plan: PurchasePlan }>(
        '/api/v1/sample/planner/simulate',
        {
          method: 'POST',
          body: JSON.stringify(samplePayload),
          skipAuth: true,
        }
      );
      return unwrapPlan(res);
    },
    enabled: isSampleMode,
    placeholderData: keepPreviousData,
  });

  const createPlanMutation = useMutation({
    mutationFn: () =>
      apiFetch<{ plan: PurchasePlan }>('/api/v1/plans', {
        method: 'POST',
        body: JSON.stringify({
          name: newPlanName.trim() || 'Weekly Replenishment Plan',
          budget_minor: parseMajorToMinor(newBudgetMajor) ?? 0,
          location_codes: newWarehouse.trim() ? [newWarehouse.trim()] : [],
          service_target: Number(newServiceTarget) || 0.95,
          promo_uplift_pct: 0,
          supplier_delay_days: 0,
          delayed_supplier_code: null,
          is_baseline: true,
        }),
      }),
    onSuccess: (res) => {
      setActionError(null);
      setCreateOpen(false);
      setSelectedPlanId(res.plan.id);
      toast({
        title: 'Purchase plan optimized',
        description: `${res.plan.name} (v${res.plan.version}) ready for review.`,
        tone: 'teal',
      });
      void queryClient.invalidateQueries({ queryKey: ['plans-list'] });
      void queryClient.invalidateQueries({ queryKey: ['plan-detail', res.plan.id] });
    },
    onError: (err) => setActionError(err),
  });

  const lineOverrideMutation = useMutation({
    mutationFn: async (vars: {
      lineId: string;
      overrideQty: string;
      overrideReason: string;
      version: number;
    }) => {
      const res = await apiFetch<PurchasePlan | { plan: PurchasePlan }>(
        `/api/v1/plans/${selectedPlanId}/lines/${vars.lineId}`,
        {
          method: 'PATCH',
          body: JSON.stringify({
            expected_version: vars.version,
            override_qty: vars.overrideQty,
            override_reason: vars.overrideReason,
          }),
        }
      );
      return unwrapPlan(res);
    },
    onSuccess: () => {
      setConflictError(null);
      setActionError(null);
      setEditingLine(null);
      toast({
        title: 'Line override saved',
        description: 'Plan version incremented and audit log updated.',
        tone: 'teal',
      });
      void queryClient.invalidateQueries({ queryKey: ['plan-detail', selectedPlanId] });
      void queryClient.invalidateQueries({ queryKey: ['plans-list'] });
    },
    onError: (err) => {
      if (err instanceof ApiClientError && err.status === 409) {
        setConflictError(err);
        setEditingLine(null);
      } else {
        setActionError(err);
      }
    },
  });

  const scenarioMutation = useMutation({
    mutationFn: () =>
      apiFetch<ScenarioCompareResponse>(`/api/v1/plans/${selectedPlanId}/scenarios`, {
        method: 'POST',
        body: JSON.stringify({
          name: scenName.trim() || 'Scenario comparison',
          budget_minor: parseMajorToMinor(scenBudgetMajor) ?? 0,
          service_target: Number(scenServiceTarget) || 0.95,
          promo_uplift_pct: Number(scenPromoPct) || 0,
          supplier_delay_days: Number(scenDelayDays) || 0,
          delayed_supplier_code: scenDelayedSupplier || null,
        }),
      }),
    onSuccess: (res) => {
      setActionError(null);
      setScenarioResult(res);
      setScenarioOpen(false);
      toast({
        title: 'Scenario comparison computed',
        description: `${res.scenario_plan.name} compared against active plan.`,
        tone: 'blue',
      });
    },
    onError: (err) => setActionError(err),
  });

  const workflowMutation = useMutation({
    mutationFn: async (vars: {
      action: 'submit' | 'approve' | 'reject' | 'reopen';
      version: number;
      comment: string;
    }) => {
      const res = await apiFetch<PurchasePlan | { plan: PurchasePlan }>(
        `/api/v1/plans/${selectedPlanId}/${vars.action}`,
        {
          method: 'POST',
          body: JSON.stringify({
            expected_version: vars.version,
            comment: vars.comment.trim() || undefined,
          }),
        }
      );
      return unwrapPlan(res);
    },
    onSuccess: (updatedPlan, vars) => {
      setConflictError(null);
      setActionError(null);
      setReviewAction(null);
      setReviewComment('');
      toast({
        title: `Plan ${vars.action} confirmed`,
        description: `Status is now ${updatedPlan.status} (v${updatedPlan.version}).`,
        tone: vars.action === 'reject' ? 'amber' : 'teal',
      });
      void queryClient.invalidateQueries({ queryKey: ['plan-detail', selectedPlanId] });
      void queryClient.invalidateQueries({ queryKey: ['plans-list'] });
    },
    onError: (err) => {
      if (err instanceof ApiClientError && err.status === 409) {
        setConflictError(err);
        setReviewAction(null);
      } else {
        setActionError(err);
      }
    },
  });

  const plan: PurchasePlan | undefined = isSampleMode
    ? sampleSimQuery.data
    : activePlanQuery.data;

  const isLoading = isSampleMode
    ? sampleSimQuery.isLoading
    : plansListQuery.isLoading || (Boolean(selectedPlanId) && activePlanQuery.isLoading);

  const loadError = isSampleMode
    ? sampleSimQuery.error
    : plansListQuery.error || activePlanQuery.error;

  const handleSaveOverride = (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingLine || !plan) return;
    if (!overrideReasonInput.trim()) {
      setOverrideValidationErr('Override reason is mandatory when adjusting order quantity.');
      return;
    }
    const qtyNum = Number(overrideQtyInput);
    if (!Number.isFinite(qtyNum) || qtyNum < 0) {
      setOverrideValidationErr('Enter a valid non-negative override quantity.');
      return;
    }
    setOverrideValidationErr(null);
    lineOverrideMutation.mutate({
      lineId: editingLine.id,
      overrideQty: overrideQtyInput.trim(),
      overrideReason: overrideReasonInput.trim(),
      version: plan.version,
    });
  };

  const handleExport = async (format: 'csv' | 'xlsx' | 'pdf') => {
    if (!plan || !exportAllowed) return;
    setActionError(null);
    setExportingFmt(format);
    try {
      if (isSampleMode) {
        await apiDownload('/api/v1/sample/export', `stockmind-sample-plan.${format}`, {
          method: 'POST',
          skipAuth: true,
          body: JSON.stringify({
            export_type: format,
            format,
            ...samplePayload,
          }),
        });
      } else {
        const res = await apiFetch<ExportCreateResponse>('/api/v1/exports', {
          method: 'POST',
          body: JSON.stringify({
            export_type: format,
            resource_type: 'plan',
            resource_id: plan.id,
          }),
        });
        await apiDownload(
          res.download_url || `/api/v1/exports/${res.export_id}/download`,
          `stockmind-plan-v${plan.version}.${format}`
        );
      }
      toast({
        title: `${format.toUpperCase()} export downloaded`,
        description: isSampleMode
          ? 'Generated from live Sample Store optimizer.'
          : `Plan v${plan.version} exported cleanly.`,
        tone: 'teal',
      });
    } catch (err) {
      setActionError(err);
    } finally {
      setExportingFmt(null);
    }
  };

  const filteredLines = useMemo(() => {
    if (!plan) return [];
    if (activeTab === 'funded') {
      return plan.lines.filter(
        (l) => l.status_flag === 'ok' || l.status_flag === 'expedite_or_transfer'
      );
    }
    if (activeTab === 'deferred') {
      return plan.lines.filter(
        (l) =>
          l.status_flag === 'deferred' ||
          l.status_flag === 'blocked_missing_cost' ||
          l.status_flag === 'infeasible'
      );
    }
    return plan.lines;
  }, [plan, activeTab]);

  const supplierGroups = useMemo(() => {
    const groups = new Map<
      string,
      { supplierCode: string; supplierName: string; totalCostMinor: number; lines: PlanLine[] }
    >();
    for (const line of filteredLines) {
      const code = line.supplier_code || 'UNASSIGNED';
      const name = line.supplier_name || 'Unassigned supplier';
      const existing = groups.get(code) ?? {
        supplierCode: code,
        supplierName: name,
        totalCostMinor: 0,
        lines: [],
      };
      existing.totalCostMinor += line.line_cost_minor;
      existing.lines.push(line);
      groups.set(code, existing);
    }
    return Array.from(groups.values());
  }, [filteredLines]);

  const sampleBaselineDiff = useMemo(() => {
    if (!isSampleMode || !pinnedSampleBaseline || !plan) return null;
    const cashDelta = plan.totals.funded_cost_minor - pinnedSampleBaseline.totals.funded_cost_minor;
    const deferredDelta =
      plan.totals.deferred_lines - pinnedSampleBaseline.totals.deferred_lines;
    const baseLineMap = new Map(pinnedSampleBaseline.lines.map((l) => [`${l.sku}:${l.location_code}`, l]));
    const changed = plan.lines
      .map((l) => {
        const prev = baseLineMap.get(`${l.sku}:${l.location_code}`);
        const prevQty = Number(prev?.recommended_order_qty ?? 0);
        const currQty = Number(l.recommended_order_qty);
        return {
          sku: l.sku,
          location_code: l.location_code,
          prevQty,
          currQty,
          delta: currQty - prevQty,
        };
      })
      .filter((x) => Math.abs(x.delta) > 0.0001);

    return { cashDelta, deferredDelta, changed };
  }, [isSampleMode, pinnedSampleBaseline, plan]);

  const twoPersonBlocked =
    !isSampleMode &&
    Boolean(activeWorkspace?.two_person_review) &&
    Boolean(plan?.submitted_by) &&
    plan?.submitted_by === me?.user.id;

  if (isLoading) {
    return <PageSkeleton rows={7} />;
  }

  if (loadError) {
    return (
      <div className="space-y-4">
        <h1 className="text-xl font-semibold text-[#102A33]">Purchase Planner</h1>
        <ErrorBanner
          error={loadError}
          onRetry={() => (isSampleMode ? sampleSimQuery.refetch() : activePlanQuery.refetch())}
        />
      </div>
    );
  }

  const supplierOptions = [
    { value: '', label: 'None' },
    ...(suppliersQuery.data?.suppliers.map((s) => ({
      value: s.supplier_code,
      label: `${s.supplier_name} (${s.supplier_code})`,
    })) ?? []),
  ];

  const availableLocations = Array.from(
    new Set((plan?.lines ?? []).map((l) => l.location_code))
  ).sort();

  return (
    <div className="space-y-6 pb-16 sm:pb-6">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-xl sm:text-2xl font-semibold tracking-tight text-[#102A33]">
              Budget-Constrained Purchase Planner
            </h1>
            {plan && (
              <>
                <PlanStatusBadge status={plan.status} />
                <Badge tone="neutral">v{plan.version}</Badge>
                <Badge tone="blue">{plan.solver_used}</Badge>
              </>
            )}
          </div>
          <p className="mt-1 text-xs sm:text-sm text-[#415B63]">
            HiGHS integer pack optimization respecting MOQs, supplier minimum spends, and cash
            ceilings.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {!isSampleMode && planSummaries.length > 0 && (
            <Select
              ariaLabel="Select purchase plan"
              value={selectedPlanId}
              onValueChange={(v) => {
                setSelectedPlanId(v);
                setConflictError(null);
                setScenarioResult(null);
              }}
              options={planSummaries.map((p) => ({
                value: p.id,
                label: `${p.name} (v${p.version} · ${p.status})`,
              }))}
            />
          )}

          {canEditLines && (
            <Dialog open={createOpen} onOpenChange={setCreateOpen}>
              <DialogTrigger asChild>
                <Button size="sm">
                  <Plus className="h-4 w-4" />
                  New plan
                </Button>
              </DialogTrigger>
              <DialogContent title="Generate new purchase plan">
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    createPlanMutation.mutate();
                  }}
                  className="space-y-3.5"
                >
                  <div>
                    <Label htmlFor="np-name">Plan name</Label>
                    <Input
                      id="np-name"
                      required
                      value={newPlanName}
                      onChange={(e) => setNewPlanName(e.target.value)}
                    />
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div>
                      <Label htmlFor="np-budget">
                        Budget ({activeWorkspace?.currency ?? 'INR'})
                      </Label>
                      <Input
                        id="np-budget"
                        type="number"
                        min={0}
                        required
                        value={newBudgetMajor}
                        onChange={(e) => setNewBudgetMajor(e.target.value)}
                      />
                    </div>
                    <div>
                      <Label>Service level target</Label>
                      <Select
                        ariaLabel="Service level target"
                        value={newServiceTarget}
                        onValueChange={setNewServiceTarget}
                        options={[
                          { value: '0.90', label: '90%' },
                          { value: '0.95', label: '95%' },
                          { value: '0.98', label: '98%' },
                          { value: '0.99', label: '99%' },
                        ]}
                        className="w-full"
                      />
                    </div>
                  </div>
                  <div>
                    <Label htmlFor="np-loc">Filter warehouse code (optional)</Label>
                    <Input
                      id="np-loc"
                      placeholder="Leave empty for all warehouses"
                      value={newWarehouse}
                      onChange={(e) => setNewWarehouse(e.target.value)}
                    />
                  </div>
                  <div className="pt-2 flex justify-end gap-2">
                    <Button variant="outline" onClick={() => setCreateOpen(false)}>
                      Cancel
                    </Button>
                    <Button type="submit" loading={createPlanMutation.isPending}>
                      Optimize &amp; create
                    </Button>
                  </div>
                </form>
              </DialogContent>
            </Dialog>
          )}

          {plan && (
            <div className="flex items-center gap-1.5">
              {(['csv', 'xlsx', 'pdf'] as const).map((fmt) => (
                <Button
                  key={fmt}
                  variant="outline"
                  size="sm"
                  disabled={!exportAllowed}
                  loading={exportingFmt === fmt}
                  title={
                    exportAllowed
                      ? `Export ${fmt.toUpperCase()}`
                      : 'Exports are restricted for your role'
                  }
                  onClick={() => void handleExport(fmt)}
                >
                  <Download className="h-3.5 w-3.5" />
                  {fmt.toUpperCase()}
                </Button>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* 409 Optimistic Concurrency Conflict Banner */}
      {conflictError && (
        <div
          role="alert"
          className="rounded-xl border border-[#F0D3A0] bg-[#FDF3E3] p-4 flex flex-wrap items-center justify-between gap-3 text-xs text-[#875000]"
        >
          <div className="flex items-start gap-2.5">
            <AlertTriangle className="h-5 w-5 shrink-0 mt-0.5" />
            <div>
              <div className="font-semibold text-sm">
                Plan modified concurrently (409 Version Mismatch)
              </div>
              <p className="mt-0.5 text-[#102A33]">{conflictError.message}</p>
            </div>
          </div>
          <Button
            size="sm"
            variant="secondary"
            onClick={() => {
              setConflictError(null);
              void activePlanQuery.refetch();
            }}
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Reload latest plan
          </Button>
        </div>
      )}

      {Boolean(actionError) && <ErrorBanner error={actionError} title="Planner action error" />}

      {/* Sample Mode Interactive Scenario Parameters */}
      {isSampleMode && (
        <Card className="p-4">
          <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
            <div className="text-xs font-semibold text-[#102A33] flex items-center gap-1.5">
              <FlaskConical className="h-4 w-4 text-[#315AC3]" />
              Interactive Sample Scenario Controls (ephemeral simulation)
            </div>
            {plan && (
              <div className="flex items-center gap-2">
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => setPinnedSampleBaseline(plan)}
                >
                  {pinnedSampleBaseline ? 'Update pinned baseline' : 'Pin current as baseline'}
                </Button>
                {pinnedSampleBaseline && (
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => setPinnedSampleBaseline(null)}
                  >
                    Clear comparison
                  </Button>
                )}
              </div>
            )}
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-6 gap-3 items-end">
            <div>
              <Label htmlFor="sp-budget">Budget (INR)</Label>
              <Input
                id="sp-budget"
                type="number"
                min={0}
                step={5000}
                value={sampleBudgetMajor}
                onChange={(e) => setSampleBudgetMajor(e.target.value)}
              />
            </div>
            <div>
              <Label>Warehouse</Label>
              <Select
                ariaLabel="Sample warehouse"
                value={sampleWarehouse}
                onValueChange={setSampleWarehouse}
                options={[
                  { value: '', label: 'All warehouses' },
                  ...availableLocations.map((l) => ({ value: l, label: l })),
                ]}
                className="w-full"
              />
            </div>
            <div>
              <Label>Service target</Label>
              <Select
                ariaLabel="Sample service target"
                value={sampleServiceTarget}
                onValueChange={setSampleServiceTarget}
                options={[
                  { value: '0.90', label: '90%' },
                  { value: '0.95', label: '95%' },
                  { value: '0.98', label: '98%' },
                  { value: '0.99', label: '99%' },
                ]}
                className="w-full"
              />
            </div>
            <div>
              <Label htmlFor="sp-promo">Promo uplift (%)</Label>
              <Input
                id="sp-promo"
                type="number"
                min={0}
                max={200}
                value={samplePromoUplift}
                onChange={(e) => setSamplePromoUplift(e.target.value)}
              />
            </div>
            <div>
              <Label>Delayed supplier</Label>
              <Select
                ariaLabel="Delayed supplier"
                value={sampleDelayedSupplier}
                onValueChange={setSampleDelayedSupplier}
                options={supplierOptions}
                className="w-full"
              />
            </div>
            <div>
              <Label htmlFor="sp-delay">Delay (days)</Label>
              <Input
                id="sp-delay"
                type="number"
                min={0}
                max={30}
                value={sampleDelayDays}
                onChange={(e) => setSampleDelayDays(e.target.value)}
              />
            </div>
          </div>

          {/* Quick Scenario Prompts Chip Strip */}
          <div className="mt-4 pt-3 border-t border-[#EDF3F1] flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-[#415B63]">
              <Sparkles className="h-3 w-3 text-[#006C60]" />
              Quick decision prompts:
            </span>
            {QUICK_SCENARIO_PRESETS.map((preset) => {
              const isActive =
                sampleBudgetMajor === preset.budgetMajor &&
                sampleDelayDays === preset.delayDays &&
                sampleDelayedSupplier === preset.delayedSupplier &&
                samplePromoUplift === preset.promoUplift &&
                sampleServiceTarget === preset.serviceTarget;
              return (
                <button
                  key={preset.id}
                  type="button"
                  title={preset.shortHint}
                  onClick={() => {
                    setSampleBudgetMajor(preset.budgetMajor);
                    setSampleDelayDays(preset.delayDays);
                    setSampleDelayedSupplier(preset.delayedSupplier);
                    setSamplePromoUplift(preset.promoUplift);
                    setSampleServiceTarget(preset.serviceTarget);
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
            {sampleSimQuery.isFetching && (
              <span className="ml-auto text-[11px] text-[#006C60] font-medium">
                Optimizing…
              </span>
            )}
          </div>
        </Card>
      )}

      {!plan ? (
        <EmptyState
          title="No purchase plans created yet"
          description="Generate your first constrained purchase plan once sales history, stock snapshot, and supplier unit costs are loaded."
          action={
            canEditLines ? (
              <Button onClick={() => setCreateOpen(true)}>
                <Plus className="h-4 w-4" />
                Create purchase plan
              </Button>
            ) : undefined
          }
        />
      ) : (
        <>
          {/* Stale / Infeasible Alerts */}
          {plan.stale_reason && (
            <div className="rounded-xl border border-[#F0D3A0] bg-[#FDF3E3] p-4 text-xs text-[#875000] flex items-center gap-2.5">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              <span>
                <strong>Plan marked stale:</strong> {plan.stale_reason}
              </span>
            </div>
          )}
          {!plan.is_feasible && plan.infeasibility_reason && (
            <div className="rounded-xl border border-[#F1BCC2] bg-[#FCECEF] p-4 text-xs text-[#B32635] flex items-center gap-2.5">
              <XCircle className="h-4 w-4 shrink-0" />
              <span>
                <strong>Infeasible constraints:</strong> {plan.infeasibility_reason}
              </span>
            </div>
          )}

          {/* Unconstrained vs Funded KPI Comparison */}
          <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
            <StaggerItem index={0}>
              <KpiCard
                label="Unconstrained ideal spend"
                tone="blue"
                value={
                  <AnimatedNumber
                    value={plan.totals.unconstrained_cost_minor}
                    formatter={(v) => formatMoneyMinor(Math.round(v), plan.currency)}
                  />
                }
                subtext="Total cost to cover 100% of raw needs + MOQs"
              />
            </StaggerItem>
            <StaggerItem index={1}>
              <KpiCard
                label="Funded purchase spend"
                tone="teal"
                value={
                  <AnimatedNumber
                    value={plan.totals.funded_cost_minor}
                    formatter={(v) => formatMoneyMinor(Math.round(v), plan.currency)}
                  />
                }
                subtext={`${plan.totals.funded_lines} funded lines · Budget ${formatMoneyMinor(
                  plan.budget_minor,
                  plan.currency,
                  { nullLabel: 'Uncapped' }
                )}`}
              />
            </StaggerItem>
            <StaggerItem index={2}>
              <KpiCard
                label="Remaining budget cash"
                tone="default"
                value={
                  plan.totals.remaining_budget_minor !== null ? (
                    <AnimatedNumber
                      value={plan.totals.remaining_budget_minor}
                      formatter={(v) => formatMoneyMinor(Math.round(v), plan.currency)}
                    />
                  ) : (
                    'No budget cap'
                  )
                }
                subtext={`${plan.totals.deferred_lines} deferred lines`}
              />
            </StaggerItem>
            <StaggerItem index={3}>
              <KpiCard
                label="Urgent & blocked lines"
                tone={
                  plan.totals.expedite_lines + plan.totals.blocked_missing_cost_lines > 0
                    ? 'red'
                    : 'teal'
                }
                value={`${plan.totals.expedite_lines} expedite · ${plan.totals.blocked_missing_cost_lines} missing cost`}
                subtext={`Service target ${(plan.scenario_inputs.service_target * 100).toFixed(0)}%`}
              />
            </StaggerItem>
          </div>

          {/* Sample Pinned Baseline Comparison */}
          {sampleBaselineDiff && (
            <Card className="p-4 border-l-4 border-l-[#315AC3] bg-[#FAFDFC] space-y-2">
              <div className="text-xs font-semibold text-[#102A33]">
                Comparison vs Pinned Baseline
              </div>
              <div className="flex flex-wrap gap-6 text-xs tabular-nums">
                <span>
                  Cash delta:{' '}
                  <strong
                    className={
                      sampleBaselineDiff.cashDelta > 0 ? 'text-[#B32635]' : 'text-[#006C60]'
                    }
                  >
                    {sampleBaselineDiff.cashDelta >= 0 ? '+' : ''}
                    {formatMoneyMinor(sampleBaselineDiff.cashDelta, plan.currency)}
                  </strong>
                </span>
                <span>
                  Deferred lines delta:{' '}
                  <strong>
                    {sampleBaselineDiff.deferredDelta >= 0 ? '+' : ''}
                    {sampleBaselineDiff.deferredDelta}
                  </strong>
                </span>
                <span>
                  SKUs with quantity shifts: <strong>{sampleBaselineDiff.changed.length}</strong>
                </span>
              </div>
            </Card>
          )}

          {/* Live Scenario Comparison Output */}
          {scenarioResult && (
            <Card className="p-4 border-l-4 border-l-[#315AC3] bg-[#FAFDFC] space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="text-sm font-semibold text-[#102A33]">
                  Scenario Result: {scenarioResult.scenario_plan.name}
                </div>
                <Button size="sm" variant="ghost" onClick={() => setScenarioResult(null)}>
                  Dismiss
                </Button>
              </div>
              <div className="flex flex-wrap gap-6 text-xs tabular-nums">
                <span>
                  Cash delta:{' '}
                  <strong>
                    {scenarioResult.diff.cash_delta_minor >= 0 ? '+' : ''}
                    {formatMoneyMinor(scenarioResult.diff.cash_delta_minor, plan.currency)}
                  </strong>
                </span>
                <span>
                  At-risk SKU delta:{' '}
                  <strong>
                    {scenarioResult.diff.risk_delta_skus >= 0 ? '+' : ''}
                    {scenarioResult.diff.risk_delta_skus}
                  </strong>
                </span>
                <span>
                  Scenario funded total:{' '}
                  <strong>
                    {formatMoneyMinor(
                      scenarioResult.scenario_plan.totals.funded_cost_minor,
                      plan.currency
                    )}
                  </strong>
                </span>
              </div>
              {scenarioResult.diff.qty_deltas.length > 0 && (
                <div className="overflow-x-auto rounded-lg border border-[#D5E0DD] bg-white">
                  <table className="w-full text-left text-xs tabular-nums">
                    <thead className="bg-[#EDF3F1] text-[#25434D]">
                      <tr>
                        <th className="px-3 py-2 font-semibold">SKU</th>
                        <th className="px-3 py-2 font-semibold">Location</th>
                        <th className="px-3 py-2 font-semibold text-right">Baseline Qty</th>
                        <th className="px-3 py-2 font-semibold text-right">Scenario Qty</th>
                        <th className="px-3 py-2 font-semibold text-right">Delta</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#EDF3F1]">
                      {scenarioResult.diff.qty_deltas.slice(0, 12).map((d) => (
                        <tr key={`${d.sku}-${d.location_code}`}>
                          <td className="px-3 py-1.5 font-medium">{d.sku}</td>
                          <td className="px-3 py-1.5">{d.location_code}</td>
                          <td className="px-3 py-1.5 text-right">{d.baseline_qty}</td>
                          <td className="px-3 py-1.5 text-right">{d.scenario_qty}</td>
                          <td className="px-3 py-1.5 text-right font-semibold">{d.delta_qty}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>
          )}

          {/* Live Governance Actions & Scenario Drawer */}
          {!isSampleMode && (
            <Card className="p-4 flex flex-wrap items-center justify-between gap-3">
              <div className="space-y-1 text-xs text-[#415B63]">
                <div className="font-semibold text-[#102A33] flex items-center gap-2">
                  Approval &amp; Scenario Controls
                  {!exportAllowed && (
                    <Badge tone="amber">Export restricted for current role</Badge>
                  )}
                </div>
                {twoPersonBlocked && (
                  <div className="text-[#875000] flex items-center gap-1.5">
                    <ShieldAlert className="h-3.5 w-3.5 shrink-0" />
                    Two-person review enabled: a different owner or approver must approve this
                    submitted plan.
                  </div>
                )}
              </div>

              <div className="flex flex-wrap items-center gap-2">
                {canEditLines && (
                  <Dialog open={scenarioOpen} onOpenChange={setScenarioOpen}>
                    <DialogTrigger asChild>
                      <Button variant="outline" size="sm">
                        <FlaskConical className="h-3.5 w-3.5 text-[#315AC3]" />
                        Run what-if scenario
                      </Button>
                    </DialogTrigger>
                    <DialogContent title="Run what-if scenario comparison">
                      <form
                        onSubmit={(e) => {
                          e.preventDefault();
                          scenarioMutation.mutate();
                        }}
                        className="space-y-3.5"
                      >
                        <div>
                          <Label htmlFor="sc-name">Scenario label</Label>
                          <Input
                            id="sc-name"
                            required
                            value={scenName}
                            onChange={(e) => setScenName(e.target.value)}
                          />
                        </div>
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                          <div>
                            <Label htmlFor="sc-budget">Budget ({plan.currency})</Label>
                            <Input
                              id="sc-budget"
                              type="number"
                              min={0}
                              value={scenBudgetMajor}
                              onChange={(e) => setScenBudgetMajor(e.target.value)}
                            />
                          </div>
                          <div>
                            <Label>Service target</Label>
                            <Select
                              ariaLabel="Scenario service target"
                              value={scenServiceTarget}
                              onValueChange={setScenServiceTarget}
                              options={[
                                { value: '0.90', label: '90%' },
                                { value: '0.95', label: '95%' },
                                { value: '0.98', label: '98%' },
                                { value: '0.99', label: '99%' },
                              ]}
                              className="w-full"
                            />
                          </div>
                        </div>
                        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                          <div>
                            <Label htmlFor="sc-promo">Promo uplift (%)</Label>
                            <Input
                              id="sc-promo"
                              type="number"
                              min={0}
                              value={scenPromoPct}
                              onChange={(e) => setScenPromoPct(e.target.value)}
                            />
                          </div>
                          <div>
                            <Label>Delayed supplier</Label>
                            <Select
                              ariaLabel="Delayed supplier"
                              value={scenDelayedSupplier}
                              onValueChange={setScenDelayedSupplier}
                              options={supplierOptions}
                              className="w-full"
                            />
                          </div>
                          <div>
                            <Label htmlFor="sc-delay">Delay (days)</Label>
                            <Input
                              id="sc-delay"
                              type="number"
                              min={0}
                              value={scenDelayDays}
                              onChange={(e) => setScenDelayDays(e.target.value)}
                            />
                          </div>
                        </div>
                        <div className="pt-2 flex justify-end gap-2">
                          <Button variant="outline" onClick={() => setScenarioOpen(false)}>
                            Cancel
                          </Button>
                          <Button type="submit" loading={scenarioMutation.isPending}>
                            Compare scenario
                          </Button>
                        </div>
                      </form>
                    </DialogContent>
                  </Dialog>
                )}

                {canEditLines && plan.status === 'draft' && (
                  <Button size="sm" onClick={() => setReviewAction('submit')}>
                    <Send className="h-3.5 w-3.5" />
                    Submit for approval
                  </Button>
                )}

                {canApproveReject && plan.status === 'in_review' && (
                  <>
                    <Button
                      size="sm"
                      disabled={twoPersonBlocked}
                      onClick={() => setReviewAction('approve')}
                    >
                      <CheckCircle2 className="h-3.5 w-3.5" />
                      Approve
                    </Button>
                    <Button
                      size="sm"
                      variant="danger"
                      onClick={() => setReviewAction('reject')}
                    >
                      <XCircle className="h-3.5 w-3.5" />
                      Reject
                    </Button>
                  </>
                )}

                {(canEditLines || canApproveReject) &&
                  (plan.status === 'approved' ||
                    plan.status === 'rejected' ||
                    plan.status === 'stale' ||
                    plan.status === 'in_review') && (
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => setReviewAction('reopen')}
                    >
                      <RotateCcw className="h-3.5 w-3.5" />
                      Reopen draft
                    </Button>
                  )}
              </div>
            </Card>
          )}

          {/* Lines View Tabs + Supplier Grouping */}
          <Card>
            <CardHeader
              title="Order Recommendations"
              description="Compare unconstrained vs funded pack quantities, shortfalls, and reason-logged overrides."
              actions={
                <div className="flex flex-wrap items-center gap-2">
                  <Tabs
                    value={activeTab}
                    onValueChange={(v) => setActiveTab(v as 'all' | 'funded' | 'deferred')}
                  >
                    <TabsList>
                      <TabsTrigger value="all">All ({plan.lines.length})</TabsTrigger>
                      <TabsTrigger value="funded">Funded ({plan.totals.funded_lines})</TabsTrigger>
                      <TabsTrigger value="deferred">
                        Deferred / Blocked (
                        {plan.totals.deferred_lines + plan.totals.blocked_missing_cost_lines})
                      </TabsTrigger>
                    </TabsList>
                  </Tabs>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => setGroupBySupplier((g) => !g)}
                  >
                    <Layers className="h-3.5 w-3.5" />
                    {groupBySupplier ? 'Flat table' : 'Group by supplier'}
                  </Button>
                </div>
              }
            />

            {filteredLines.length === 0 ? (
              <div className="p-6 text-center text-sm text-[#415B63]">
                No lines in this filter view.
              </div>
            ) : groupBySupplier ? (
              <div className="divide-y divide-[#D5E0DD]">
                {supplierGroups.map((grp) => (
                  <div key={grp.supplierCode}>
                    <div className="bg-[#F5F8F7] px-4 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs">
                      <div className="font-semibold text-[#102A33]">
                        {grp.supplierName}{' '}
                        <span className="font-normal text-[#415B63]">
                          ({grp.supplierCode} · {grp.lines.length} SKUs)
                        </span>
                      </div>
                      <div className="font-semibold text-[#102A33] tabular-nums whitespace-nowrap">
                        Supplier spend: {formatMoneyMinor(grp.totalCostMinor, plan.currency)}
                      </div>
                    </div>
                    <PlanLinesTable
                      lines={grp.lines}
                      currency={plan.currency}
                      prefix={prefix}
                      canEdit={canEditLines && plan.status === 'draft'}
                      onEditLine={(line) => {
                        setEditingLine(line);
                        setOverrideQtyInput(line.override_qty ?? line.recommended_order_qty);
                        setOverrideReasonInput(line.override_reason ?? '');
                        setOverrideValidationErr(null);
                      }}
                    />
                  </div>
                ))}
              </div>
            ) : (
              <PlanLinesTable
                lines={filteredLines}
                currency={plan.currency}
                prefix={prefix}
                canEdit={canEditLines && plan.status === 'draft'}
                onEditLine={(line) => {
                  setEditingLine(line);
                  setOverrideQtyInput(line.override_qty ?? line.recommended_order_qty);
                  setOverrideReasonInput(line.override_reason ?? '');
                  setOverrideValidationErr(null);
                }}
              />
            )}
          </Card>

          {/* Review Decisions History */}
          {!isSampleMode && (
            <Card>
              <CardHeader
                title="Plan Review & Approval Log"
                description="Audit trail of submissions, two-person review policy checks, and rejections"
              />
              <div className="divide-y divide-[#EDF3F1]">
                {plan.review_decisions.length === 0 ? (
                  <div className="p-4 text-xs text-[#415B63]">
                    No review transitions recorded on this plan yet.
                  </div>
                ) : (
                  plan.review_decisions.map((d, idx) => (
                    <div
                      key={d.id ?? `${d.created_at}-${idx}`}
                      className="px-4 py-3 flex flex-wrap items-center justify-between gap-2 text-xs"
                    >
                      <div>
                        <span className="font-semibold text-[#102A33] capitalize">{d.decision}</span>{' '}
                        by {d.actor_email || d.actor || 'user'}
                        {d.policy_rule && (
                          <Badge tone="neutral" className="ml-2">
                            {d.policy_rule}
                          </Badge>
                        )}
                        {d.comment && <div className="text-[#25434D] mt-0.5">{d.comment}</div>}
                      </div>
                      <span className="text-[#415B63] tabular-nums">
                        {formatDateTime(d.created_at)}
                      </span>
                    </div>
                  ))
                )}
              </div>
            </Card>
          )}
        </>
      )}

      {/* Override Qty Dialog (Mandatory Reason Validation) */}
      <Dialog open={Boolean(editingLine)} onOpenChange={(o) => !o && setEditingLine(null)}>
        <DialogContent
          title={editingLine ? `Override order quantity — ${editingLine.sku}` : 'Override line'}
          description={
            editingLine
              ? `Pack size ${editingLine.pack_size} · MOQ ${editingLine.moq} · Plan v${plan?.version}`
              : undefined
          }
        >
          <form onSubmit={handleSaveOverride} className="space-y-4">
            {overrideValidationErr && (
              <div
                role="alert"
                className="rounded-lg border border-[#F1BCC2] bg-[#FCECEF] p-3 text-xs text-[#B32635]"
              >
                {overrideValidationErr}
              </div>
            )}
            <div>
              <Label htmlFor="ov-qty">Override purchase quantity</Label>
              <Input
                id="ov-qty"
                type="number"
                min={0}
                step="any"
                required
                value={overrideQtyInput}
                onChange={(e) => setOverrideQtyInput(e.target.value)}
              />
              {editingLine && (
                <p className="mt-1 text-[11px] text-[#415B63]">
                  Model recommended: {editingLine.recommended_order_qty} (Unconstrained:{' '}
                  {editingLine.unconstrained_order_qty})
                </p>
              )}
            </div>
            <div>
              <Label htmlFor="ov-reason">Mandatory override reason</Label>
              <Input
                id="ov-reason"
                required
                placeholder="e.g., Negotiated split truck with supplier"
                value={overrideReasonInput}
                onChange={(e) => setOverrideReasonInput(e.target.value)}
              />
            </div>
            <div className="flex justify-end gap-2 pt-1">
              <Button variant="outline" onClick={() => setEditingLine(null)}>
                Cancel
              </Button>
              <Button type="submit" loading={lineOverrideMutation.isPending}>
                Save override
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>

      {/* Submit / Approve / Reject / Reopen Dialog */}
      <Dialog open={Boolean(reviewAction)} onOpenChange={(o) => !o && setReviewAction(null)}>
        <DialogContent
          title={
            reviewAction === 'submit'
              ? 'Submit plan for approval'
              : reviewAction === 'approve'
                ? 'Approve purchase plan'
                : reviewAction === 'reject'
                  ? 'Reject purchase plan'
                  : 'Reopen plan as draft'
          }
          description={`Plan version ${plan?.version ?? ''}`}
        >
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (!reviewAction || !plan) return;
              workflowMutation.mutate({
                action: reviewAction,
                version: plan.version,
                comment: reviewComment,
              });
            }}
            className="space-y-4"
          >
            <div>
              <Label htmlFor="wf-comment">
                {reviewAction === 'reject' ? 'Rejection reason (required)' : 'Review note (optional)'}
              </Label>
              <Input
                id="wf-comment"
                required={reviewAction === 'reject'}
                placeholder={
                  reviewAction === 'reject'
                    ? 'Explain budget or risk issue...'
                    : 'Optional note for audit trail'
                }
                value={reviewComment}
                onChange={(e) => setReviewComment(e.target.value)}
              />
            </div>
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setReviewAction(null)}>
                Cancel
              </Button>
              <Button
                type="submit"
                variant={reviewAction === 'reject' ? 'danger' : 'primary'}
                loading={workflowMutation.isPending}
              >
                Confirm {reviewAction}
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>

      {/* Sticky Mobile Action Bar (360px / 390px / 768px) */}
      {plan && (
        <div className="md:hidden fixed bottom-0 inset-x-0 z-20 border-t border-[#D5E0DD] bg-white/95 backdrop-blur-xs px-4 py-2.5 flex items-center justify-between gap-2 shadow-[0_-2px_8px_rgba(16,42,51,0.06)]">
          <div className="min-w-0 text-xs tabular-nums">
            <div className="text-[#415B63]">Funded</div>
            <div className="font-semibold text-[#102A33] truncate">
              {formatMoneyMinor(plan.totals.funded_cost_minor, plan.currency)}
            </div>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            {exportAllowed && (
              <Button
                variant="outline"
                size="sm"
                loading={exportingFmt === 'csv'}
                onClick={() => void handleExport('csv')}
              >
                <Download className="h-3.5 w-3.5" />
                CSV
              </Button>
            )}
            {!isSampleMode && canEditLines && plan.status === 'draft' && (
              <Button size="sm" onClick={() => setReviewAction('submit')}>
                <Send className="h-3.5 w-3.5" />
                Submit
              </Button>
            )}
            {!isSampleMode && canApproveReject && plan.status === 'in_review' && (
              <Button
                size="sm"
                disabled={twoPersonBlocked}
                onClick={() => setReviewAction('approve')}
              >
                <CheckCircle2 className="h-3.5 w-3.5" />
                Approve
              </Button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function PlanLinesTable({
  lines,
  currency,
  prefix,
  canEdit,
  onEditLine,
}: {
  lines: PlanLine[];
  currency: string;
  prefix: string;
  canEdit: boolean;
  onEditLine: (line: PlanLine) => void;
}) {
  return (
    <>
      <div className="hidden md:block overflow-x-auto">
        <table className="w-full text-left text-xs border-collapse tabular-nums">
          <thead className="bg-[#EDF3F1]/70 text-[#25434D] border-b border-[#D5E0DD]">
            <tr>
              <th className="px-4 py-2 font-semibold">SKU / Location</th>
              <th className="px-3 py-2 font-semibold text-right">Avail / Inb</th>
              <th className="px-3 py-2 font-semibold text-right">Target / Need</th>
              <th className="px-3 py-2 font-semibold text-right">Unconstrained</th>
              <th className="px-3 py-2 font-semibold text-right">Funded / Final</th>
              <th className="px-3 py-2 font-semibold text-right">Line Cost</th>
              <th className="px-3 py-2 font-semibold">Risk / Status</th>
              {canEdit && <th className="px-3 py-2 font-semibold text-right">Edit</th>}
            </tr>
          </thead>
          <tbody className="divide-y divide-[#EDF3F1]">
            {lines.map((line) => (
              <tr key={line.id} className="hover:bg-[#F5F8F7]">
                <td className="px-4 py-2.5">
                  <Link
                    to={`${prefix}/inventory/${encodeURIComponent(
                      line.sku
                    )}?location_code=${encodeURIComponent(line.location_code)}`}
                    className="font-semibold text-[#006C60] hover:underline"
                  >
                    {line.sku}
                  </Link>
                  <div className="text-[#102A33] truncate max-w-[200px]">{line.product_name}</div>
                  <div className="text-[11px] text-[#415B63]">
                    {line.location_code} · Pack {line.pack_size} · MOQ {line.moq}
                  </div>
                </td>
                <td className="px-3 py-2.5 text-right">
                  <div>{formatQty(line.available_stock, undefined, currency)}</div>
                  <div className="text-[11px] text-[#006C60]">
                    +{formatQty(line.eligible_inbound, undefined, currency)}
                  </div>
                </td>
                <td className="px-3 py-2.5 text-right">
                  <div>{formatQty(line.target_stock, undefined, currency)}</div>
                  <div className="text-[11px] text-[#415B63]">
                    Need {formatQty(line.raw_need, undefined, currency)}
                  </div>
                </td>
                <td className="px-3 py-2.5 text-right text-[#415B63]">
                  {formatQty(line.unconstrained_order_qty, undefined, currency)}
                </td>
                <td className="px-3 py-2.5 text-right">
                  <div className="font-semibold text-[#102A33]">
                    {formatQty(
                      line.override_qty ?? line.recommended_order_qty,
                      undefined,
                      currency
                    )}
                  </div>
                  {line.override_qty !== null && (
                    <div className="text-[10px] text-[#315AC3]" title={line.override_reason || ''}>
                      Override: {line.override_reason}
                    </div>
                  )}
                </td>
                <td className="px-3 py-2.5 text-right font-semibold whitespace-nowrap">
                  {line.unit_cost_minor === null
                    ? 'Cost missing'
                    : formatMoneyMinor(line.line_cost_minor, currency)}
                </td>
                <td className="px-3 py-2.5 space-y-1">
                  <StatusFlagBadge status={line.status_flag} />
                  {line.earliest_shortfall_date && (
                    <div className="text-[10px] text-[#B32635]">
                      Short {formatDate(line.earliest_shortfall_date)} (
                      {formatNumber(Number(line.uncovered_units), 0, currency)}u)
                    </div>
                  )}
                </td>
                {canEdit && (
                  <td className="px-3 py-2.5 text-right">
                    <Button variant="ghost" size="sm" onClick={() => onEditLine(line)}>
                      Override
                    </Button>
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* Mobile Cards */}
      <div className="md:hidden divide-y divide-[#EDF3F1]">
        {lines.map((line) => (
          <div key={line.id} className="p-4 space-y-2.5">
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <Link
                  to={`${prefix}/inventory/${encodeURIComponent(
                    line.sku
                  )}?location_code=${encodeURIComponent(line.location_code)}`}
                  className="text-sm font-semibold text-[#006C60] hover:underline"
                >
                  {line.sku}
                </Link>
                <div className="text-xs text-[#415B63] truncate">{line.product_name}</div>
                <div className="text-[11px] text-[#415B63]">
                  {line.location_code} · Pack {line.pack_size} · MOQ {line.moq}
                </div>
              </div>
              <StatusFlagBadge status={line.status_flag} />
            </div>

            <div className="grid grid-cols-3 gap-2 text-xs tabular-nums">
              <div>
                <span className="text-[#415B63] block">Unconstrained</span>
                <span>{formatQty(line.unconstrained_order_qty, undefined, currency)}</span>
              </div>
              <div>
                <span className="text-[#415B63] block">Final Order</span>
                <strong className="text-[#102A33]">
                  {formatQty(line.override_qty ?? line.recommended_order_qty, undefined, currency)}
                </strong>
              </div>
              <div>
                <span className="text-[#415B63] block">Cost</span>
                <strong className="text-[#102A33] whitespace-nowrap">
                  {line.unit_cost_minor === null
                    ? 'Cost missing'
                    : formatMoneyMinor(line.line_cost_minor, currency)}
                </strong>
              </div>
            </div>

            {line.override_reason && (
              <div className="text-[11px] text-[#315AC3]">Override: {line.override_reason}</div>
            )}

            {canEdit && (
              <Button
                variant="outline"
                size="sm"
                className="w-full"
                onClick={() => onEditLine(line)}
              >
                Override quantity
              </Button>
            )}
          </div>
        ))}
      </div>
    </>
  );
}
