import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, Award, Info, Play, RefreshCw, Square, Upload } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { apiFetch, buildQueryString, newIdempotencyKey } from '../lib/api';
import {
  formatDate,
  formatMoneyMinor,
  formatNumber,
  formatPercent,
  formatWape,
} from '../lib/format';
import type { ForecastLabResponse, JobStatusResponse } from '../types/api';
import { Badge, ConfidenceBadge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { Card, CardHeader } from '../components/ui/Card';
import { EmptyState, ErrorBanner } from '../components/ui/DataState';
import { AnimatedMeter } from '../components/ui/Motion';
import { Input, Label, Select } from '../components/ui/Select';
import { PageSkeleton } from '../components/ui/Skeleton';
import { useToast } from '../components/ui/Toast';

export function ForecastLabPage({ isSampleMode = false }: { isSampleMode?: boolean }) {
  const { role, activeWorkspace } = useAuth();
  const queryClient = useQueryClient();
  const { toast } = useToast();

  const prefix = isSampleMode ? '/sample' : '';
  const currency = activeWorkspace?.currency ?? 'INR';
  const canRunForecast = !isSampleMode && (role === 'owner' || role === 'planner');

  const [horizonDays, setHorizonDays] = useState('14');
  const [segment, setSegment] = useState('all');
  const [baselineModel, setBaselineModel] = useState('');
  const [candidateModel, setCandidateModel] = useState('');
  const [cutoffDateInput, setCutoffDateInput] = useState('');
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [runError, setRunError] = useState<unknown>(null);

  const qs = buildQueryString({
    horizon_days: horizonDays,
    segment: segment === 'all' ? undefined : segment,
  });

  const labQuery = useQuery<ForecastLabResponse, Error>({
    queryKey: ['forecast-lab', isSampleMode ? 'sample' : 'live', qs],
    queryFn: () =>
      apiFetch<ForecastLabResponse>(
        isSampleMode ? `/api/v1/sample/forecast-lab${qs}` : `/api/v1/backtests${qs}`,
        { skipAuth: isSampleMode }
      ),
    placeholderData: keepPreviousData,
  });

  const jobQuery = useQuery<JobStatusResponse, Error>({
    queryKey: ['job', activeJobId],
    queryFn: () => apiFetch<JobStatusResponse>(`/api/v1/jobs/${activeJobId}`),
    enabled: Boolean(activeJobId) && !isSampleMode,
    refetchInterval: (query) => {
      const st = query.state.data?.status;
      if (st === 'completed' || st === 'failed' || st === 'cancelled') {
        return false;
      }
      return 1500;
    },
  });

  const triggerForecast = useMutation({
    mutationFn: () =>
      apiFetch<{ job_id: string; run_id: string; status: string }>('/api/v1/forecasts', {
        method: 'POST',
        body: JSON.stringify({
          cutoff_date: cutoffDateInput || undefined,
          horizon_days: Number(horizonDays) || 14,
          granularity: 'daily',
          idempotency_key: newIdempotencyKey(),
        }),
      }),
    onSuccess: (res) => {
      setRunError(null);
      if (res.job_id) {
        setActiveJobId(res.job_id);
      }
      toast({
        title: 'Rolling backtest queued',
        description: `Evaluating ${horizonDays}-day horizon cleanly with zero target leakage.`,
        tone: 'blue',
      });
      void queryClient.invalidateQueries({ queryKey: ['forecast-lab'] });
    },
    onError: (err) => setRunError(err),
  });

  const jobControlMutation = useMutation({
    mutationFn: (action: 'resume' | 'cancel') =>
      apiFetch<JobStatusResponse>(`/api/v1/jobs/${activeJobId}/${action}`, { method: 'POST' }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['job', activeJobId] });
      void queryClient.invalidateQueries({ queryKey: ['forecast-lab'] });
    },
    onError: (err) => setRunError(err),
  });

  const data = labQuery.data;

  const modelNames = useMemo(() => {
    const names = new Set<string>();
    data?.models.forEach((m) => names.add(m.model_name));
    return Array.from(names);
  }, [data?.models]);

  const effectiveBaseline =
    baselineModel ||
    data?.models.find((m) => m.model_name.includes('naive') || m.model_name.includes('ma'))
      ?.model_name ||
    data?.models[0]?.baseline_name ||
    modelNames[0] ||
    '';

  const effectiveCandidate =
    candidateModel ||
    data?.models.find((m) => m.is_winner)?.model_name ||
    modelNames.find((n) => n !== effectiveBaseline) ||
    modelNames[0] ||
    '';

  const baselineRow = data?.models.find((m) => m.model_name === effectiveBaseline);
  const candidateRow = data?.models.find((m) => m.model_name === effectiveCandidate);

  if (labQuery.isLoading) {
    return <PageSkeleton rows={6} />;
  }

  if (labQuery.isError) {
    return (
      <div className="space-y-4">
        <h1 className="text-xl font-semibold text-[#102A33]">Forecast &amp; Backtest Lab</h1>
        <ErrorBanner error={labQuery.error} onRetry={() => labQuery.refetch()} />
      </div>
    );
  }

  if (!data) return null;

  const jobStatus = jobQuery.data;
  const maxMae = Math.max(1, ...data.models.map((m) => m.mae));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-xl sm:text-2xl font-semibold tracking-tight text-[#102A33]">
            Forecast &amp; Backtest Lab
          </h1>
          <p className="mt-1 text-xs sm:text-sm text-[#415B63] tabular-nums">
            Cutoff <strong className="text-[#102A33]">{formatDate(data.cutoff_date)}</strong> ·
            Horizon {data.horizon_days} days
            {data.random_seed !== null && data.random_seed !== undefined
              ? ` · Seed ${data.random_seed}`
              : ''}
            {data.data_version ? ` · Data ${data.data_version.slice(0, 14)}` : ''}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() => labQuery.refetch()}
            loading={labQuery.isFetching}
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </Button>
          {canRunForecast && (
            <Button
              size="sm"
              loading={triggerForecast.isPending}
              onClick={() => triggerForecast.mutate()}
            >
              <Play className="h-3.5 w-3.5" />
              Run rolling backtest
            </Button>
          )}
        </div>
      </div>

      {Boolean(runError) && <ErrorBanner error={runError} title="Forecast run error" />}

      {/* Durable Async Job Status */}
      {jobStatus && (
        <Card className="p-4 bg-[#FAFDFC] border-[#B2DDD6]">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="space-y-1">
              <div className="text-xs font-semibold text-[#102A33] flex items-center gap-2">
                Forecast job <span className="font-mono">{jobStatus.id.slice(0, 8)}</span>
                <Badge
                  tone={
                    jobStatus.status === 'completed'
                      ? 'teal'
                      : jobStatus.status === 'failed'
                        ? 'red'
                        : 'blue'
                  }
                >
                  {jobStatus.status}
                </Badge>
              </div>
              <div className="text-xs text-[#415B63] tabular-nums">
                Progress: {jobStatus.progress_pct}% ({jobStatus.cursor_offset} /{' '}
                {jobStatus.total_items} items)
              </div>
              {jobStatus.error_message && (
                <div className="text-xs text-[#B32635]">{jobStatus.error_message}</div>
              )}
            </div>
            <div className="flex items-center gap-2">
              {jobStatus.status === 'failed' && (
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => jobControlMutation.mutate('resume')}
                  loading={jobControlMutation.isPending}
                >
                  Resume
                </Button>
              )}
              {(jobStatus.status === 'queued' || jobStatus.status === 'running') && (
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => jobControlMutation.mutate('cancel')}
                  loading={jobControlMutation.isPending}
                >
                  <Square className="h-3 w-3" />
                  Cancel
                </Button>
              )}
              {jobStatus.status === 'completed' && (
                <Button
                  size="sm"
                  variant="primary"
                  onClick={() => {
                    setActiveJobId(null);
                    void labQuery.refetch();
                  }}
                >
                  Load updated results
                </Button>
              )}
            </div>
          </div>
          <div className="mt-2.5 h-2 w-full rounded-full bg-[#D5E0DD] overflow-hidden">
            <div
              className="h-full bg-[#006C60] transition-[width] duration-300"
              style={{ width: `${Math.min(100, Math.max(0, jobStatus.progress_pct))}%` }}
            />
          </div>
        </Card>
      )}

      {/* Controls Bar */}
      <Card className="p-4">
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3 items-end">
          <div>
            <Label>Evaluation horizon</Label>
            <Select
              ariaLabel="Evaluation horizon"
              value={horizonDays}
              onValueChange={setHorizonDays}
              options={[
                { value: '7', label: '7 days' },
                { value: '14', label: '14 days' },
                { value: '30', label: '30 days' },
                { value: '90', label: '90 days' },
              ]}
              className="w-full"
            />
          </div>

          <div>
            <Label>Demand segment</Label>
            <Select
              ariaLabel="Demand segment"
              value={segment}
              onValueChange={setSegment}
              options={[
                { value: 'all', label: 'All segments' },
                { value: 'steady', label: 'Steady' },
                { value: 'seasonal', label: 'Seasonal' },
                { value: 'intermittent', label: 'Intermittent' },
                { value: 'cold_start', label: 'Cold start (< 7d)' },
              ]}
              className="w-full"
            />
          </div>

          <div>
            <Label>Baseline model</Label>
            <Select
              ariaLabel="Baseline model"
              value={effectiveBaseline}
              onValueChange={setBaselineModel}
              options={modelNames.map((n) => ({ value: n, label: n }))}
              className="w-full"
              disabled={modelNames.length === 0}
            />
          </div>

          <div>
            <Label>Candidate model</Label>
            <Select
              ariaLabel="Candidate model"
              value={effectiveCandidate}
              onValueChange={setCandidateModel}
              options={modelNames.map((n) => ({ value: n, label: n }))}
              className="w-full"
              disabled={modelNames.length === 0}
            />
          </div>

          {canRunForecast && (
            <div>
              <Label htmlFor="lab-cutoff">Run cutoff date (optional)</Label>
              <Input
                id="lab-cutoff"
                type="date"
                value={cutoffDateInput}
                onChange={(e) => setCutoffDateInput(e.target.value)}
              />
            </div>
          )}
        </div>
      </Card>

      {data.insufficient_history_note && (
        <div className="rounded-xl border border-[#F0D3A0] bg-[#FDF3E3] p-4 text-xs text-[#875000] flex items-start gap-2.5">
          <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" />
          <div>
            <div className="font-semibold">Insufficient history fallback active</div>
            <p className="mt-0.5">{data.insufficient_history_note}</p>
          </div>
        </div>
      )}

      {data.models.length === 0 ? (
        <EmptyState
          title="No backtest metrics available yet"
          description="Import sales history (ideally 28+ days per SKU) and run a rolling-origin backtest to compare statistical models against naive baselines."
          action={
            !isSampleMode ? (
              <Link to="/imports">
                <Button>
                  <Upload className="h-4 w-4" />
                  Import sales history
                </Button>
              </Link>
            ) : undefined
          }
        />
      ) : (
        <>
          {/* Baseline vs Candidate Comparison */}
          {baselineRow && candidateRow && (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              <Card className="p-4 sm:p-5 space-y-3">
                <div className="flex items-center justify-between">
                  <div>
                    <div className="text-xs font-medium text-[#415B63]">Baseline comparator</div>
                    <div className="text-base font-semibold text-[#102A33]">
                      {baselineRow.model_name}
                    </div>
                  </div>
                  <Badge tone="neutral">{baselineRow.demand_segment}</Badge>
                </div>
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs tabular-nums">
                  <div>
                    <span className="text-[#415B63] block">MAE</span>
                    <strong className="text-sm text-[#102A33]">{baselineRow.mae.toFixed(2)}</strong>
                  </div>
                  <div>
                    <span className="text-[#415B63] block">WAPE</span>
                    <strong className="text-sm text-[#102A33]">
                      {formatWape(baselineRow.wape)}
                    </strong>
                  </div>
                  <div>
                    <span className="text-[#415B63] block">Signed bias</span>
                    <strong className="text-sm text-[#102A33]">
                      {baselineRow.signed_bias >= 0 ? '+' : ''}
                      {baselineRow.signed_bias.toFixed(2)}
                    </strong>
                  </div>
                  <div>
                    <span className="text-[#415B63] block">Fill rate (sim)</span>
                    <strong className="text-sm text-[#102A33]">
                      {formatPercent(baselineRow.sim_fill_rate)}
                    </strong>
                  </div>
                </div>
              </Card>

              <Card className="p-4 sm:p-5 space-y-3 border-t-2 border-t-[#006C60]">
                <div className="flex items-center justify-between">
                  <div>
                    <div className="text-xs font-medium text-[#415B63]">Candidate model</div>
                    <div className="text-base font-semibold text-[#102A33] flex items-center gap-2">
                      {candidateRow.model_name}
                      {candidateRow.is_winner && (
                        <Badge tone="teal">
                          <Award className="h-3 w-3" />
                          Winner
                        </Badge>
                      )}
                    </div>
                  </div>
                  <Badge tone="blue">{candidateRow.demand_segment}</Badge>
                </div>
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs tabular-nums">
                  <div>
                    <span className="text-[#415B63] block">MAE</span>
                    <strong className="text-sm text-[#102A33]">{candidateRow.mae.toFixed(2)}</strong>
                  </div>
                  <div>
                    <span className="text-[#415B63] block">WAPE</span>
                    <strong className="text-sm text-[#102A33]">
                      {formatWape(candidateRow.wape)}
                    </strong>
                  </div>
                  <div>
                    <span className="text-[#415B63] block">Signed bias</span>
                    <strong className="text-sm text-[#102A33]">
                      {candidateRow.signed_bias >= 0 ? '+' : ''}
                      {candidateRow.signed_bias.toFixed(2)}
                    </strong>
                  </div>
                  <div>
                    <span className="text-[#415B63] block">Fill rate (sim)</span>
                    <strong className="text-sm text-[#006C60]">
                      {formatPercent(candidateRow.sim_fill_rate)}
                    </strong>
                  </div>
                </div>
              </Card>
            </div>
          )}

          {/* Visual MAE Bar Comparison + Full Rolling-Origin Metrics Table */}
          <Card>
            <CardHeader
              title="Rolling-origin accuracy & simulated replenishment metrics"
              description="Signed bias = mean(forecast - actual): positive values indicate overforecasting. WAPE shows 'Unavailable' when actual sum = 0."
            />
            <div className="p-4 sm:p-5 space-y-5">
              {/* Inline Metric Explainers */}
              <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5 text-[11px]">
                <div className="rounded-lg border border-[#D5E0DD] bg-[#FAFDFC] px-3 py-2 flex items-start gap-2">
                  <Info className="h-3.5 w-3.5 text-[#315AC3] shrink-0 mt-0.5" />
                  <span>
                    <strong className="text-[#102A33]">WAPE:</strong>{' '}
                    <span className="text-[#415B63]">
                      Volume-weighted absolute error. Shows &ldquo;Unavailable&rdquo; when actual
                      sum is 0.
                    </span>
                  </span>
                </div>
                <div className="rounded-lg border border-[#D5E0DD] bg-[#FAFDFC] px-3 py-2 flex items-start gap-2">
                  <Info className="h-3.5 w-3.5 text-[#006C60] shrink-0 mt-0.5" />
                  <span>
                    <strong className="text-[#102A33]">Signed Bias:</strong>{' '}
                    <span className="text-[#415B63]">
                      mean(forecast − actual). Positive = overforecasting; negative = underforecasting.
                    </span>
                  </span>
                </div>
                <div className="rounded-lg border border-[#D5E0DD] bg-[#FAFDFC] px-3 py-2 flex items-start gap-2">
                  <Info className="h-3.5 w-3.5 text-[#875000] shrink-0 mt-0.5" />
                  <span>
                    <strong className="text-[#102A33]">P10–P90 Coverage:</strong>{' '}
                    <span className="text-[#415B63]">
                      Share of realized days inside prediction band (80% nominal calibration target).
                    </span>
                  </span>
                </div>
              </div>

              {/* Clean horizontal MAE bars */}
              <div className="space-y-2.5">
                <div className="text-xs font-semibold text-[#25434D]">
                  Mean Absolute Error (MAE) — lower is better
                </div>
                <div className="space-y-2">
                  {data.models.map((m) => {
                    const pct = Math.max(4, Math.round((m.mae / maxMae) * 100));
                    return (
                      <div
                        key={`${m.model_name}-${m.demand_segment}-${m.horizon_days}-bar`}
                        className="grid grid-cols-12 items-center gap-2 text-xs tabular-nums"
                      >
                        <div className="col-span-4 sm:col-span-3 truncate font-medium text-[#102A33]">
                          {m.model_name}
                        </div>
                        <div className="col-span-6 sm:col-span-7">
                          <AnimatedMeter
                            pct={pct}
                            tone={m.is_winner ? 'teal' : 'blue'}
                            heightClass="h-4"
                          />
                        </div>
                        <div className="col-span-2 text-right font-semibold text-[#102A33]">
                          {m.mae.toFixed(2)}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>

              <div className="overflow-x-auto rounded-lg border border-[#D5E0DD]">
                <table className="w-full text-left text-xs border-collapse tabular-nums">
                  <thead className="bg-[#EDF3F1] text-[#25434D] border-b border-[#D5E0DD]">
                    <tr>
                      <th className="px-3 py-2.5 font-semibold">Model</th>
                      <th className="px-3 py-2.5 font-semibold">Segment</th>
                      <th className="px-3 py-2.5 font-semibold text-right">n</th>
                      <th className="px-3 py-2.5 font-semibold text-right">MAE</th>
                      <th className="px-3 py-2.5 font-semibold text-right">WAPE</th>
                      <th className="px-3 py-2.5 font-semibold text-right">Signed Bias</th>
                      <th className="px-3 py-2.5 font-semibold text-right">P10–P90 Cov.</th>
                      <th className="px-3 py-2.5 font-semibold text-right">Sim Fill Rate</th>
                      <th className="px-3 py-2.5 font-semibold text-right">Stockout Days</th>
                      <th className="px-3 py-2.5 font-semibold text-right">Sim Avg Inv</th>
                      <th className="px-3 py-2.5 font-semibold text-right">Sim Cash Req</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#EDF3F1]">
                    {data.models.map((m) => (
                      <tr
                        key={`${m.model_name}-${m.demand_segment}-${m.horizon_days}`}
                        className="hover:bg-[#F5F8F7]"
                      >
                        <td className="px-3 py-2.5 font-semibold text-[#102A33] whitespace-nowrap">
                          {m.model_name}
                          {m.is_winner && (
                            <Badge tone="teal" className="ml-1.5">
                              Winner
                            </Badge>
                          )}
                        </td>
                        <td className="px-3 py-2.5 capitalize text-[#415B63]">
                          {m.demand_segment}
                        </td>
                        <td className="px-3 py-2.5 text-right">{formatNumber(m.sample_size, 0)}</td>
                        <td className="px-3 py-2.5 text-right font-medium">{m.mae.toFixed(2)}</td>
                        <td className="px-3 py-2.5 text-right font-medium">
                          {formatWape(m.wape)}
                        </td>
                        <td className="px-3 py-2.5 text-right">
                          {m.signed_bias >= 0 ? '+' : ''}
                          {m.signed_bias.toFixed(2)}
                        </td>
                        <td className="px-3 py-2.5 text-right">
                          {formatPercent(m.interval_coverage)}
                        </td>
                        <td className="px-3 py-2.5 text-right font-medium text-[#006C60]">
                          {formatPercent(m.sim_fill_rate)}
                        </td>
                        <td className="px-3 py-2.5 text-right">
                          {m.sim_stockout_days ?? '—'}
                        </td>
                        <td className="px-3 py-2.5 text-right whitespace-nowrap">
                          {m.sim_avg_inventory_minor !== undefined &&
                          m.sim_avg_inventory_minor !== null
                            ? formatMoneyMinor(m.sim_avg_inventory_minor, currency)
                            : '—'}
                        </td>
                        <td className="px-3 py-2.5 text-right whitespace-nowrap">
                          {m.sim_cash_required_minor !== undefined &&
                          m.sim_cash_required_minor !== null
                            ? formatMoneyMinor(m.sim_cash_required_minor, currency)
                            : '—'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </Card>

          {/* Per-SKU Forecast Assignments */}
          {data.sku_results.length > 0 && (
            <Card>
              <CardHeader
                title="Per-SKU model selection & cold-start fallbacks"
                description="Cold-start SKUs (< 7 days history) fall back explicitly to low/insufficient confidence."
              />
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs border-collapse tabular-nums">
                  <thead className="bg-[#EDF3F1] text-[#25434D] border-b border-[#D5E0DD]">
                    <tr>
                      <th className="px-4 py-2.5 font-semibold">SKU</th>
                      <th className="px-3 py-2.5 font-semibold">Segment</th>
                      <th className="px-3 py-2.5 font-semibold">Selected Model</th>
                      <th className="px-3 py-2.5 font-semibold">Confidence</th>
                      <th className="px-3 py-2.5 font-semibold text-right">History Days</th>
                      <th className="px-3 py-2.5 font-semibold text-right">MAE</th>
                      <th className="px-4 py-2.5 font-semibold text-right">WAPE</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#EDF3F1]">
                    {data.sku_results.map((row) => (
                      <tr
                        key={`${row.sku}-${row.location_code ?? 'all'}`}
                        className="hover:bg-[#F5F8F7]"
                      >
                        <td className="px-4 py-2.5 font-semibold text-[#102A33]">
                          <Link
                            to={`${prefix}/inventory/${encodeURIComponent(row.sku)}${
                              row.location_code
                                ? `?location_code=${encodeURIComponent(row.location_code)}`
                                : ''
                            }`}
                            className="text-[#006C60] hover:underline"
                          >
                            {row.sku}
                          </Link>
                          {row.product_name && (
                            <span className="ml-2 font-normal text-[#415B63]">
                              {row.product_name}
                            </span>
                          )}
                        </td>
                        <td className="px-3 py-2.5 capitalize">{row.demand_segment}</td>
                        <td className="px-3 py-2.5 font-mono">{row.selected_model}</td>
                        <td className="px-3 py-2.5">
                          <ConfidenceBadge level={row.confidence_level} />
                        </td>
                        <td className="px-3 py-2.5 text-right">{row.history_days ?? '—'}</td>
                        <td className="px-3 py-2.5 text-right">
                          {row.mae !== null && row.mae !== undefined ? row.mae.toFixed(2) : '—'}
                        </td>
                        <td className="px-4 py-2.5 text-right">{formatWape(row.wape)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          )}
        </>
      )}
    </div>
  );
}
