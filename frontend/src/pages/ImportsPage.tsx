import React, { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  Link2,
  Play,
  RefreshCw,
  RotateCcw,
  Square,
  Unplug,
  Upload,
} from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { apiDownload, apiFetch, ApiClientError, newIdempotencyKey } from '../lib/api';
import { formatDateTime } from '../lib/format';
import type {
  ImportCommitResponse,
  ImportDatasetType,
  ImportIssue,
  ImportPreviewResponse,
  ImportUploadResponse,
  IntegrationsResponse,
  JobStatusResponse,
} from '../types/api';
import { Badge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { Card, CardHeader } from '../components/ui/Card';
import { ErrorBanner } from '../components/ui/DataState';
import { AnimatedMeter } from '../components/ui/Motion';
import { Input, Label, Select } from '../components/ui/Select';
import { useToast } from '../components/ui/Toast';

const DATASET_OPTIONS: Array<{ value: ImportDatasetType; label: string; canonicalFields: string[] }> = [
  {
    value: 'sales_history',
    label: 'Sales History (daily orders & returns)',
    canonicalFields: ['sale_date', 'sku', 'location_code', 'quantity', 'status', 'unit', 'is_promo'],
  },
  {
    value: 'stock_snapshot',
    label: 'Current Stock Snapshot',
    canonicalFields: [
      'as_of_at',
      'sku',
      'location_code',
      'physical_on_hand',
      'reserved_units',
      'unavailable_units',
      'unreserved_backorders',
    ],
  },
  {
    value: 'products_suppliers',
    label: 'Products, Suppliers & Unit Costs',
    canonicalFields: [
      'sku',
      'product_name',
      'category',
      'base_unit',
      'supplier_code',
      'supplier_name',
      'purchase_unit',
      'unit_conversion_factor',
      'unit_cost_minor',
      'currency',
      'lead_time_days',
      'moq_units',
      'pack_size_units',
    ],
  },
  {
    value: 'open_pos',
    label: 'Open Purchase Orders',
    canonicalFields: [
      'po_number',
      'po_line_ref',
      'sku',
      'location_code',
      'ordered_qty',
      'received_qty',
      'expected_arrival_date',
      'confirmed',
    ],
  },
  {
    value: 'promotions',
    label: 'Promotions & Future Uplift Calendar',
    canonicalFields: ['sku', 'location_code', 'start_date', 'end_date', 'uplift_pct'],
  },
];

export function ImportsPage() {
  const { role } = useAuth();
  const queryClient = useQueryClient();
  const { toast } = useToast();

  const canImport = role === 'owner' || role === 'planner';
  const isOwner = role === 'owner';

  const [datasetType, setDatasetType] = useState<ImportDatasetType>('sales_history');
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [selectedSheet, setSelectedSheet] = useState<string>('');
  const [uploadResult, setUploadResult] = useState<ImportUploadResponse | null>(null);
  const [columnMapping, setColumnMapping] = useState<Record<string, string>>({});
  const [datePreference, setDatePreference] = useState<'DMY' | 'MDY' | ''>('');
  const [needsDateConfirm, setNeedsDateConfirm] = useState(false);

  const [previewResult, setPreviewResult] = useState<ImportPreviewResponse | null>(null);
  const [extraIssues, setExtraIssues] = useState<ImportIssue[] | null>(null);
  const [commitResult, setCommitResult] = useState<ImportCommitResponse | null>(null);
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [reversedBatchId, setReversedBatchId] = useState<string | null>(null);
  const [importError, setImportError] = useState<unknown>(null);

  // Shopify connector state
  const [shopDomain, setShopDomain] = useState('');
  const [shopifyMsg, setShopifyMsg] = useState<string | null>(null);
  const [shopifyErr, setShopifyErr] = useState<unknown>(null);

  const integrationsQuery = useQuery<IntegrationsResponse, Error>({
    queryKey: ['integrations'],
    queryFn: () => apiFetch<IntegrationsResponse>('/api/v1/integrations'),
  });

  const jobQuery = useQuery<JobStatusResponse, Error>({
    queryKey: ['import-job', activeJobId],
    queryFn: () => apiFetch<JobStatusResponse>(`/api/v1/jobs/${activeJobId}`),
    enabled: Boolean(activeJobId),
    refetchInterval: (query) => {
      const st = query.state.data?.status;
      if (st === 'completed' || st === 'failed' || st === 'cancelled') return false;
      return 1500;
    },
  });

  const currentDatasetConfig =
    DATASET_OPTIONS.find((d) => d.value === datasetType) ?? DATASET_OPTIONS[0]!;

  const handleDownloadTemplate = async (fmt: 'csv' | 'xlsx') => {
    setImportError(null);
    try {
      await apiDownload(
        `/api/v1/imports/templates/${datasetType}?format=${fmt}`,
        `stockmind-${datasetType}-template.${fmt}`
      );
      toast({
        title: `${fmt.toUpperCase()} template downloaded`,
        description: `Template for ${datasetType.replace('_', ' ')} is ready.`,
        tone: 'teal',
      });
    } catch (err) {
      setImportError(err);
    }
  };

  const uploadMutation = useMutation({
    mutationFn: async (sheetOverride?: string) => {
      if (!selectedFile) throw new Error('Choose a CSV or XLSX file first.');
      const form = new FormData();
      form.append('file', selectedFile);
      form.append('dataset_type', datasetType);
      const sheetToUse = sheetOverride ?? selectedSheet;
      if (sheetToUse) form.append('sheet_name', sheetToUse);

      return apiFetch<ImportUploadResponse>('/api/v1/imports', {
        method: 'POST',
        body: form,
      });
    },
    onSuccess: (res) => {
      setImportError(null);
      setUploadResult(res);
      const rawMap = res.suggested_mapping ?? {};
      const canonicalSet = new Set(currentDatasetConfig.canonicalFields);
      const detectedSet = new Set(res.detected_columns ?? []);
      const normalizedMap: Record<string, string> = {};
      for (const [k, v] of Object.entries(rawMap)) {
        if (canonicalSet.has(k)) {
          normalizedMap[k] = v;
        } else if (canonicalSet.has(v) && detectedSet.has(k)) {
          normalizedMap[v] = k;
        }
      }
      setColumnMapping(normalizedMap);
      setPreviewResult(null);
      setExtraIssues(null);
      setCommitResult(null);
      setActiveJobId(null);
      setReversedBatchId(null);
      if (res.sheets.length > 0 && !selectedSheet) {
        setSelectedSheet(res.sheets[0]!);
      }
      setNeedsDateConfirm((res.ambiguous_dates?.length ?? 0) > 0);
      if ((res.ambiguous_dates?.length ?? 0) > 0 && !datePreference) {
        setDatePreference('DMY');
      }
    },
    onError: (err) => setImportError(err),
  });

  const previewMutation = useMutation({
    mutationFn: async () => {
      if (!uploadResult) throw new Error('Upload a file first.');
      return apiFetch<ImportPreviewResponse>(`/api/v1/imports/${uploadResult.batch_id}/preview`, {
        method: 'POST',
        body: JSON.stringify({
          column_mapping: columnMapping,
          date_format_preference: datePreference || undefined,
          sheet_name: selectedSheet || undefined,
        }),
      });
    },
    onSuccess: (res) => {
      setImportError(null);
      setNeedsDateConfirm(false);
      setPreviewResult(res);
    },
    onError: (err) => {
      if (err instanceof ApiClientError && err.code === 'AMBIGUOUS_DATE_FORMAT') {
        setNeedsDateConfirm(true);
      }
      setImportError(err);
    },
  });

  const commitMutation = useMutation({
    mutationFn: async () => {
      if (!uploadResult) throw new Error('No uploaded batch to commit.');
      return apiFetch<ImportCommitResponse>(`/api/v1/imports/${uploadResult.batch_id}/commit`, {
        method: 'POST',
        body: JSON.stringify({ idempotency_key: newIdempotencyKey() }),
      });
    },
    onSuccess: (res) => {
      setImportError(null);
      setCommitResult(res);
      if (res.job_id) setActiveJobId(res.job_id);
      toast({
        title: `Committed ${res.committed_rows} rows`,
        description: `Batch ${res.batch_id.slice(0, 8)} status: ${res.status}`,
        tone: 'teal',
      });
      void queryClient.invalidateQueries({ queryKey: ['overview'] });
      void queryClient.invalidateQueries({ queryKey: ['inventory'] });
    },
    onError: (err) => setImportError(err),
  });

  const reverseMutation = useMutation({
    mutationFn: async (batchId: string) =>
      apiFetch(`/api/v1/imports/${batchId}/reverse`, { method: 'POST' }),
    onSuccess: (_, batchId) => {
      setImportError(null);
      setReversedBatchId(batchId);
      toast({
        title: 'Import batch reversed atomically',
        description: `Uncommitted rows from batch ${batchId.slice(0, 8)} were rolled back.`,
        tone: 'amber',
      });
      void queryClient.invalidateQueries({ queryKey: ['overview'] });
      void queryClient.invalidateQueries({ queryKey: ['inventory'] });
    },
    onError: (err) => setImportError(err),
  });

  const jobControlMutation = useMutation({
    mutationFn: (action: 'resume' | 'cancel') =>
      apiFetch<JobStatusResponse>(`/api/v1/jobs/${activeJobId}/${action}`, { method: 'POST' }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ['import-job', activeJobId] }),
    onError: (err) => setImportError(err),
  });

  const loadAllIssues = async () => {
    if (!uploadResult) return;
    try {
      const res = await apiFetch<{ issues: ImportIssue[] }>(
        `/api/v1/imports/${uploadResult.batch_id}/issues`
      );
      setExtraIssues(res.issues ?? []);
    } catch (err) {
      setImportError(err);
    }
  };

  const shopifyConnectMutation = useMutation({
    mutationFn: () =>
      apiFetch<{ authorize_url?: string; auth_url?: string; instructions?: string }>(
        '/api/v1/integrations/shopify/connect',
        {
          method: 'POST',
          body: JSON.stringify({ shop_domain: shopDomain.trim() }),
        }
      ),
    onSuccess: (res) => {
      setShopifyErr(null);
      const url = res.authorize_url || res.auth_url;
      if (url) {
        window.location.href = url;
      } else {
        setShopifyMsg(res.instructions || 'Shopify authorization initialized.');
      }
    },
    onError: (err) => setShopifyErr(err),
  });

  const shopifyActionMutation = useMutation({
    mutationFn: ({ id, action }: { id: string; action: 'sync' | 'disconnect' }) =>
      apiFetch(`/api/v1/integrations/${id}/${action}`, { method: 'POST' }),
    onSuccess: (_, vars) => {
      setShopifyErr(null);
      setShopifyMsg(
        vars.action === 'sync' ? 'Shopify incremental sync triggered.' : 'Shopify disconnected.'
      );
      void queryClient.invalidateQueries({ queryKey: ['integrations'] });
    },
    onError: (err) => setShopifyErr(err),
  });

  const integrations = integrationsQuery.data?.integrations ?? [];
  const shopifyCard = integrations.find((i) => i.provider === 'shopify');
  const jobStatus = jobQuery.data;
  const displayedIssues = extraIssues ?? previewResult?.issues ?? [];

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl sm:text-2xl font-semibold tracking-tight text-[#102A33]">
          Imports, Templates &amp; Store Sync
        </h1>
        <p className="mt-1 text-xs sm:text-sm text-[#415B63]">
          Upload CSV/XLSX datasets with column mapping, DMY/MDY validation, rejected-row
          inspection, atomic batch reversal, or connect Shopify read-only sync.
        </p>
      </div>

      {!canImport && (
        <div
          role="alert"
          className="rounded-xl border border-[#F0D3A0] bg-[#FDF3E3] p-4 text-xs text-[#875000]"
        >
          Your role (<strong className="capitalize">{role}</strong>) has read-only access to import
          history. Only <strong>Owner</strong> and <strong>Planner</strong> roles can upload or
          commit data imports.
        </div>
      )}

      {Boolean(importError) && <ErrorBanner error={importError} title="Import pipeline notice" />}

      {/* Step 1: Dataset & Template Downloads + File Upload */}
      <Card>
        <CardHeader
          title="1. Select Dataset & Download Template"
          description="Download clean CSV or Excel templates, or upload your own export."
        />
        <div className="p-4 sm:p-5 space-y-4">
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-end">
            <div className="lg:col-span-5">
              <Label>Dataset type</Label>
              <Select
                ariaLabel="Dataset type"
                value={datasetType}
                onValueChange={(v) => {
                  setDatasetType(v as ImportDatasetType);
                  setUploadResult(null);
                  setPreviewResult(null);
                  setCommitResult(null);
                }}
                options={DATASET_OPTIONS.map((d) => ({ value: d.value, label: d.label }))}
                className="w-full"
              />
            </div>

            <div className="lg:col-span-7 flex flex-wrap items-center gap-2">
              <Button variant="outline" size="sm" onClick={() => void handleDownloadTemplate('csv')}>
                <Download className="h-3.5 w-3.5" />
                Download CSV template
              </Button>
              <Button
                variant="outline"
                size="sm"
                onClick={() => void handleDownloadTemplate('xlsx')}
              >
                <FileSpreadsheet className="h-3.5 w-3.5" />
                Download XLSX template
              </Button>
            </div>
          </div>

          <div className="rounded-xl border border-dashed border-[#BACBC6] bg-[#FAFDFC] p-4 sm:p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            <div className="space-y-1">
              <Label htmlFor="import-file-input" className="text-sm font-semibold text-[#102A33]">
                Upload CSV or Excel (.xlsx) file
              </Label>
              <input
                id="import-file-input"
                type="file"
                accept=".csv,.xlsx,.xls"
                disabled={!canImport}
                onChange={(e) => {
                  const file = e.target.files?.[0] ?? null;
                  setSelectedFile(file);
                  setSelectedSheet('');
                }}
                className="block w-full text-xs text-[#25434D] file:mr-3 file:rounded-md file:border file:border-[#BACBC6] file:bg-white file:px-3 file:py-1.5 file:text-xs file:font-medium file:text-[#102A33] hover:file:bg-[#EDF3F1] cursor-pointer"
              />
            </div>
            <Button
              disabled={!canImport || !selectedFile}
              loading={uploadMutation.isPending}
              onClick={() => uploadMutation.mutate(undefined)}
            >
              <Upload className="h-4 w-4" />
              Upload &amp; detect columns
            </Button>
          </div>
        </div>
      </Card>

      {/* Step 2: Sheet Selection, Column Mapping & Ambiguous Date Prompt */}
      {uploadResult && (
        <Card>
          <CardHeader
            title={`2. Map Columns & Validate Dates (Batch ${uploadResult.batch_id.slice(0, 8)})`}
            description="Verify detected spreadsheet columns against canonical StockMind fields."
          />
          <div className="p-4 sm:p-5 space-y-5">
            {uploadResult.sheets.length > 1 && (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 items-end">
                <div>
                  <Label>Excel worksheet</Label>
                  <Select
                    ariaLabel="Select Excel sheet"
                    value={selectedSheet}
                    onValueChange={(sheet) => {
                      setSelectedSheet(sheet);
                      uploadMutation.mutate(sheet);
                    }}
                    options={uploadResult.sheets.map((s) => ({ value: s, label: s }))}
                    className="w-full"
                  />
                </div>
              </div>
            )}

            {/* Ambiguous Date DMY vs MDY Confirmation */}
            {(needsDateConfirm || uploadResult.ambiguous_dates.length > 0) && (
              <div
                role="region"
                aria-label="Date format confirmation"
                className="rounded-xl border border-[#F0D3A0] bg-[#FDF3E3] p-4 space-y-3 text-xs text-[#875000]"
              >
                <div className="font-semibold flex items-center gap-1.5 text-sm">
                  <AlertTriangle className="h-4 w-4 shrink-0" />
                  Ambiguous dates detected — confirm DD/MM/YYYY vs MM/DD/YYYY
                </div>
                {uploadResult.ambiguous_dates.length > 0 && (
                  <p className="text-[#102A33]">
                    Sample ambiguous values:{' '}
                    <span className="font-mono">
                      {uploadResult.ambiguous_dates.slice(0, 5).join(', ')}
                    </span>
                  </p>
                )}
                <div className="flex flex-wrap items-center gap-4 text-[#102A33]">
                  <label className="inline-flex items-center gap-2 cursor-pointer font-medium">
                    <input
                      type="radio"
                      name="date-pref"
                      value="DMY"
                      checked={datePreference === 'DMY'}
                      onChange={() => setDatePreference('DMY')}
                    />
                    DD/MM/YYYY (DMY — India / UK standard)
                  </label>
                  <label className="inline-flex items-center gap-2 cursor-pointer font-medium">
                    <input
                      type="radio"
                      name="date-pref"
                      value="MDY"
                      checked={datePreference === 'MDY'}
                      onChange={() => setDatePreference('MDY')}
                    />
                    MM/DD/YYYY (MDY — US standard)
                  </label>
                </div>
              </div>
            )}

            <div className="overflow-x-auto rounded-lg border border-[#D5E0DD]">
              <table className="w-full text-left text-xs border-collapse">
                <thead className="bg-[#EDF3F1] text-[#25434D]">
                  <tr>
                    <th className="px-3 py-2 font-semibold">Target StockMind Field</th>
                    <th className="px-3 py-2 font-semibold">Uploaded Column</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#EDF3F1]">
                  {currentDatasetConfig.canonicalFields.map((field) => (
                    <tr key={field}>
                      <td className="px-3 py-2 font-mono font-medium text-[#102A33]">{field}</td>
                      <td className="px-3 py-2">
                        <Select
                          ariaLabel={`Map column for ${field}`}
                          value={columnMapping[field] ?? ''}
                          onValueChange={(col) =>
                            setColumnMapping((prev) => ({
                              ...prev,
                              [field]: col,
                            }))
                          }
                          options={[
                            { value: '', label: '(Not mapped)' },
                            ...uploadResult.detected_columns.map((c) => ({ value: c, label: c })),
                          ]}
                          className="w-full max-w-xs"
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="flex flex-wrap justify-end gap-2">
              <Button
                loading={previewMutation.isPending}
                onClick={() => previewMutation.mutate()}
                disabled={!canImport}
              >
                Preview rows &amp; validation
              </Button>
            </div>
          </div>
        </Card>
      )}

      {/* Step 3: Preview Counts, Rejected Rows Download, Commit & Reverse */}
      {previewResult && (
        <Card>
          <CardHeader
            title="3. Validation Summary & Commit"
            description="Review accepted, duplicate, and rejected rows before committing into operational tables."
            actions={
              previewResult.rejected_rows > 0 ? (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() =>
                    void apiDownload(
                      `/api/v1/imports/${previewResult.batch_id}/rejected.csv`,
                      `rejected-${previewResult.batch_id.slice(0, 8)}.csv`
                    )
                  }
                >
                  <Download className="h-3.5 w-3.5" />
                  Download rejected.csv
                </Button>
              ) : undefined
            }
          />
          <div className="p-4 sm:p-5 space-y-4">
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs tabular-nums">
              <div className="rounded-lg border border-[#D5E0DD] p-3">
                <span className="text-[#415B63] block">Total rows</span>
                <strong className="text-lg text-[#102A33]">{previewResult.total_rows}</strong>
              </div>
              <div className="rounded-lg border border-[#B2DDD6] bg-[#E6F4F2]/50 p-3">
                <span className="text-[#00554B] block">Accepted</span>
                <strong className="text-lg text-[#00554B]">{previewResult.accepted_rows}</strong>
              </div>
              <div className="rounded-lg border border-[#F0D3A0] bg-[#FDF3E3]/60 p-3">
                <span className="text-[#875000] block">Duplicates skipped</span>
                <strong className="text-lg text-[#875000]">{previewResult.duplicate_rows}</strong>
              </div>
              <div className="rounded-lg border border-[#F1BCC2] bg-[#FCECEF]/60 p-3">
                <span className="text-[#B32635] block">Rejected</span>
                <strong className="text-lg text-[#B32635]">{previewResult.rejected_rows}</strong>
              </div>
            </div>

            {displayedIssues.length > 0 && (
              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold text-[#102A33]">
                    Validation issues ({displayedIssues.length})
                  </span>
                  <Button variant="ghost" size="sm" onClick={() => void loadAllIssues()}>
                    Load full issue log
                  </Button>
                </div>
                <div className="max-h-52 overflow-auto rounded-lg border border-[#D5E0DD]">
                  <table className="w-full text-left text-xs">
                    <thead className="bg-[#EDF3F1] text-[#25434D]">
                      <tr>
                        <th className="px-3 py-2 font-semibold">Row</th>
                        <th className="px-3 py-2 font-semibold">Code</th>
                        <th className="px-3 py-2 font-semibold">Message</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#EDF3F1]">
                      {displayedIssues.map((iss, idx) => (
                        <tr key={`${iss.code}-${idx}`}>
                          <td className="px-3 py-1.5 tabular-nums">{iss.row_number ?? '—'}</td>
                          <td className="px-3 py-1.5 font-mono text-[#B32635]">{iss.code}</td>
                          <td className="px-3 py-1.5 text-[#25434D]">{iss.message}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            <div className="flex flex-wrap items-center justify-between gap-3 pt-2">
              {commitResult ? (
                <div className="flex flex-wrap items-center gap-2 text-xs text-[#00554B] font-medium">
                  <CheckCircle2 className="h-4 w-4" />
                  Committed {commitResult.committed_rows} rows (status: {commitResult.status})
                </div>
              ) : (
                <span className="text-xs text-[#415B63]">
                  Formula cells (`=`, `+`, `-`, `@`) are neutralized automatically before storage.
                </span>
              )}

              <div className="flex flex-wrap items-center gap-2">
                {commitResult && !reversedBatchId && canImport && (
                  <Button
                    variant="outline"
                    size="sm"
                    loading={reverseMutation.isPending}
                    onClick={() => reverseMutation.mutate(commitResult.batch_id)}
                  >
                    <RotateCcw className="h-3.5 w-3.5" />
                    Reverse batch
                  </Button>
                )}
                {reversedBatchId && <Badge tone="amber">Batch reversed atomically</Badge>}
                {!commitResult && canImport && (
                  <Button
                    disabled={previewResult.accepted_rows === 0}
                    loading={commitMutation.isPending}
                    onClick={() => commitMutation.mutate()}
                  >
                    <Play className="h-4 w-4" />
                    Commit accepted rows
                  </Button>
                )}
              </div>
            </div>

            {jobStatus && (
              <div className="rounded-lg border border-[#B2DDD6] bg-[#FAFDFC] p-3 text-xs space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span>
                    Import job <span className="font-mono">{jobStatus.id.slice(0, 8)}</span> ·{' '}
                    <strong>{jobStatus.status}</strong> ({jobStatus.progress_pct}%)
                  </span>
                  <div className="flex items-center gap-2">
                    {jobStatus.status === 'failed' && (
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => jobControlMutation.mutate('resume')}
                      >
                        Resume
                      </Button>
                    )}
                    {(jobStatus.status === 'queued' || jobStatus.status === 'running') && (
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => jobControlMutation.mutate('cancel')}
                      >
                        <Square className="h-3 w-3" />
                        Cancel
                      </Button>
                    )}
                  </div>
                </div>
                <AnimatedMeter
                  pct={jobStatus.progress_pct}
                  tone={jobStatus.status === 'failed' ? 'red' : 'teal'}
                  heightClass="h-1.5"
                />
              </div>
            )}
          </div>
        </Card>
      )}

      {/* Shopify Admin GraphQL Read-Only Connector */}
      <Card>
        <CardHeader
          title="Shopify Admin GraphQL Connector (Read-Only)"
          description="Syncs products, multi-location inventory levels, orders, cancellations, and refunds."
          actions={
            shopifyCard?.status === 'connected' ? (
              <Badge tone="teal">Connected</Badge>
            ) : (
              <Badge tone="amber">Connection required</Badge>
            )
          }
        />
        <div className="p-4 sm:p-5 space-y-4">
          {Boolean(shopifyErr) && <ErrorBanner error={shopifyErr} title="Shopify connector" />}
          {shopifyMsg && (
            <div className="rounded-lg border border-[#B2DDD6] bg-[#E6F4F2] p-3 text-xs text-[#00554B]">
              {shopifyMsg}
            </div>
          )}

          {shopifyCard?.status === 'connected' ? (
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div className="text-xs space-y-1">
                <div className="text-sm font-semibold text-[#102A33]">
                  {shopifyCard.shop_domain}
                </div>
                <div className="text-[#415B63]">
                  Last synced: {formatDateTime(shopifyCard.last_sync_at)}
                </div>
                {shopifyCard.last_error && (
                  <div className="text-[#B32635]">{shopifyCard.last_error}</div>
                )}
              </div>
              <div className="flex items-center gap-2">
                <Button
                  size="sm"
                  disabled={!isOwner}
                  loading={shopifyActionMutation.isPending}
                  onClick={() =>
                    shopifyActionMutation.mutate({ id: shopifyCard.id, action: 'sync' })
                  }
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  Sync now
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  disabled={!isOwner}
                  onClick={() =>
                    shopifyActionMutation.mutate({ id: shopifyCard.id, action: 'disconnect' })
                  }
                >
                  <Unplug className="h-3.5 w-3.5" />
                  Disconnect
                </Button>
              </div>
            </div>
          ) : (
            <div className="space-y-3">
              <p className="text-xs text-[#415B63]">
                Status: <strong className="text-[#875000]">Connection required</strong>. Connect a{' '}
                <code className="font-mono">*.myshopify.com</code> domain when Shopify OAuth app
                credentials are configured, or use CSV/XLSX imports above for full functionality.
              </p>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  shopifyConnectMutation.mutate();
                }}
                className="flex flex-col sm:flex-row gap-2 sm:items-end max-w-xl"
              >
                <div className="flex-1">
                  <Label htmlFor="shopify-domain">Shopify store domain</Label>
                  <Input
                    id="shopify-domain"
                    placeholder="my-store.myshopify.com"
                    required
                    disabled={!isOwner}
                    value={shopDomain}
                    onChange={(e) => setShopDomain(e.target.value)}
                  />
                </div>
                <Button
                  type="submit"
                  disabled={!isOwner}
                  loading={shopifyConnectMutation.isPending}
                >
                  <Link2 className="h-4 w-4" />
                  Connect Shopify
                </Button>
              </form>
              {!isOwner && (
                <p className="text-[11px] text-[#415B63]">
                  Only workspace owners can authorize or disconnect store integrations.
                </p>
              )}
            </div>
          )}
        </div>
      </Card>
    </div>
  );
}
