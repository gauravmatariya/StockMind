import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import {
  AlertTriangle,
  ArrowRight,
  Calculator,
  CheckCircle2,
  ChevronDown,
  Database,
  FileSpreadsheet,
  Lock,
  ShieldCheck,
  Sparkles,
  Store,
  TrendingUp,
  Upload,
  Users,
} from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { apiFetch } from '../lib/api';
import { cn, formatMoneyMinor } from '../lib/format';
import type { PurchasePlan } from '../types/api';
import { BrandLockup } from '../components/BrandMark';
import { Badge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { Card } from '../components/ui/Card';
import { AnimatedMeter, AnimatedNumber, StaggerItem } from '../components/ui/Motion';

const PREREQUISITES = [
  {
    title: '1. Sales history (CSV/XLSX or Shopify)',
    detail:
      'Daily order quantities with cancellations and returns kept separate so intermittent and seasonal demand fits cleanly without target leakage.',
  },
  {
    title: '2. Current stock snapshot',
    detail:
      'Physical on-hand, reserved commitments, unavailable units, and unreserved backorders by SKU and warehouse location.',
  },
  {
    title: '3. Supplier terms & unit purchase costs',
    detail:
      'Contractual lead times, review intervals, pack sizes, MOQs, and unit costs in minor currency units (paise/pence/cents).',
  },
  {
    title: '4. Open purchase orders (or confirmed zero)',
    detail:
      'Scheduled inbound dates split automatically between protection-period arrivals and later POs that arrive after cutoff.',
  },
];

interface HeroSandboxPreset {
  id: 'normal' | 'tight' | 'delay';
  label: string;
  budgetInr: number;
  delayDays: number;
  delayedSupplierCode: string | null;
  plannerUrl: string;
  summaryNote: string;
}

const HERO_SANDBOX_PRESETS: HeroSandboxPreset[] = [
  {
    id: 'normal',
    label: 'Normal Week ₹2.5L',
    budgetInr: 250000,
    delayDays: 0,
    delayedSupplierCode: null,
    plannerUrl: '/sample/planner?budget=250000',
    summaryNote: 'Baseline weekly cash cap across Bengaluru, Mumbai & Delhi warehouses.',
  },
  {
    id: 'tight',
    label: 'Tight Cash ₹1.2L',
    budgetInr: 120000,
    delayDays: 0,
    delayedSupplierCode: null,
    plannerUrl: '/sample/planner?budget=120000',
    summaryNote: 'HiGHS MILP prioritizes highest margin/shortage-risk packs and defers lower urgency lines.',
  },
  {
    id: 'delay',
    label: 'Nilgiri +4d Delay',
    budgetInr: 250000,
    delayDays: 4,
    delayedSupplierCode: 'SUP-NILGIRI',
    plannerUrl: '/sample/planner?budget=250000&delay=4&supplier=SUP-NILGIRI',
    summaryNote: 'Extends protection period by +4 days on Nilgiri Tea Co. and flags expedite SKUs.',
  },
];

// Deterministic Golden Case 08 illustration: Opening = 30, Demand = 10/day, PO = 50 arrives Day 6
const GOLDEN_LEDGER_DAYS = [
  { day: 1, open: 30, receipt: 0, demand: 10, close: 20, unmet: 0 },
  { day: 2, open: 20, receipt: 0, demand: 10, close: 10, unmet: 0 },
  { day: 3, open: 10, receipt: 0, demand: 10, close: 0, unmet: 0 },
  { day: 4, open: 0, receipt: 0, demand: 10, close: -10, unmet: 10 },
  { day: 5, open: -10, receipt: 0, demand: 10, close: -20, unmet: 10 },
  { day: 6, open: 0, receipt: 50, demand: 10, close: 40, unmet: 0 },
  { day: 7, open: 40, receipt: 0, demand: 10, close: 30, unmet: 0 },
];

const BENCHMARK_PROOF = [
  {
    value: '1,067,371',
    label: 'UCI Online Retail II transactions audited',
    detail: 'CC BY 4.0 GBP benchmark, cancellations separated',
  },
  {
    value: '69.39 vs 74.87',
    label: 'Mean MAE vs Seasonal Naive',
    detail: 'Rolling-origin cutoff evaluation with zero leakage',
  },
  {
    value: '98.97%',
    label: 'Simulated service fill rate',
    detail: 'Labeled under synthetic L=7 / R=7 assumption',
  },
  {
    value: '0',
    label: 'External LLM API calls in math',
    detail: '100% deterministic Python + HiGHS MILP solver',
  },
];

const TEAM_PLAYBOOKS = [
  {
    role: 'Planners & Buyers',
    icon: Calculator,
    tone: 'text-[#006C60] bg-[#E6F4F2]',
    points: [
      'Inspect 7–90 day P10/P50/P90 forecasts and daily stock ledgers per SKU.',
      'Compare unconstrained demand vs budget-constrained HiGHS MILP packs.',
      'Log reason-backed quantity overrides and run what-if delay scenarios.',
    ],
  },
  {
    role: 'Finance Approvers',
    icon: ShieldCheck,
    tone: 'text-[#315AC3] bg-[#EBF0FA]',
    points: [
      'Enforce two-person review so plan submitters cannot approve their own orders.',
      'Catch missing purchase costs or stale snapshots before releasing PO cash.',
      'Approve, reject with mandatory notes, or export clean CSV/XLSX/PDF drafts.',
    ],
  },
  {
    role: 'Store Ops & Imports',
    icon: Upload,
    tone: 'text-[#875000] bg-[#FDF3E3]',
    points: [
      'Validate CSV/XLSX uploads with DMY/MDY date resolution and rejected-row downloads.',
      'Reverse uncommitted operational import batches atomically without losing approvals.',
      'Sync Shopify Admin GraphQL read-only inventory levels when OAuth is connected.',
    ],
  },
];

const FAQ_ITEMS = [
  {
    id: 'dates',
    q: 'How does StockMind handle DD/MM/YYYY vs MM/DD/YYYY dates in Indian and UK spreadsheets?',
    a: 'During upload preview, StockMind scans date columns for ambiguous pairs (such as 04/07/2026) and pauses with an explicit DMY vs MDY confirmation prompt before committing rows—never silently flipping day and month.',
  },
  {
    id: 'cold-start',
    q: 'What happens for new SKUs with fewer than 14 days of sales history?',
    a: 'SKUs with under 7 days of history trigger an explicit low/insufficient confidence fallback, and unreliable P10–P90 quantile bands are automatically hidden below 14 days so planners never mistake thin noise for calibrated uncertainty.',
  },
  {
    id: 'security',
    q: 'How are multi-tenant isolation, currency boundaries, and session revocation enforced?',
    a: 'Every workspace locks to one explicit ISO-4217 currency (INR with en-IN grouping, GBP, or USD) and isolates data via PostgreSQL workspace scoping. Owners can revoke other active sessions immediately from Settings, and StockMind omits unconfigured OAuth buttons.',
  },
];

export function HomePage() {
  const { session } = useAuth();
  const navigate = useNavigate();

  const [activePresetId, setActivePresetId] = useState<'normal' | 'tight' | 'delay'>('normal');
  const [ledgerViewMode, setLedgerViewMode] = useState<'daily' | 'naive'>('daily');
  const [openFaqId, setOpenFaqId] = useState<string>('dates');

  const activePreset =
    HERO_SANDBOX_PRESETS.find((p) => p.id === activePresetId) ?? HERO_SANDBOX_PRESETS[0]!;

  const sandboxQuery = useQuery<PurchasePlan, Error>({
    queryKey: ['home-hero-sandbox', activePreset.id],
    queryFn: async () => {
      const res = await apiFetch<PurchasePlan | { plan: PurchasePlan }>(
        '/api/v1/sample/planner/simulate',
        {
          method: 'POST',
          skipAuth: true,
          body: JSON.stringify({
            name: activePreset.label,
            budget_inr: activePreset.budgetInr,
            budget_minor: activePreset.budgetInr * 100,
            service_target: 0.95,
            promo_uplift_pct: 0,
            supplier_delay_days: activePreset.delayDays,
            delayed_supplier_code: activePreset.delayedSupplierCode,
          }),
        }
      );
      return 'plan' in res ? res.plan : res;
    },
    placeholderData: keepPreviousData,
    retry: false,
    staleTime: 60_000,
  });

  const simPlan = sandboxQuery.data;
  const fundedSharePct =
    simPlan && simPlan.totals.unconstrained_cost_minor > 0
      ? Math.min(
          100,
          Math.round(
            (simPlan.totals.funded_cost_minor / simPlan.totals.unconstrained_cost_minor) * 100
          )
        )
      : 0;

  return (
    <div className="min-h-screen bg-[#F5F8F7] text-[#102A33] flex flex-col">
      <header className="sticky top-0 z-40 border-b border-[#D5E0DD] bg-white/85 backdrop-blur-md">
        <div className="mx-auto max-w-6xl px-3 sm:px-6 h-16 flex items-center justify-between gap-2 sm:gap-4">
          <Link to="/" aria-label="StockMind home" className="shrink-0">
            <BrandLockup />
          </Link>
          <nav className="flex items-center gap-1.5 sm:gap-3">
            <Link
              to="/sample/overview"
              className="hidden sm:inline-flex text-sm font-medium text-[#25434D] hover:text-[#102A33] px-2.5 py-1.5 rounded-md hover:bg-[#EDF3F1] transition-colors"
            >
              Sample Store
            </Link>
            {session ? (
              <Button size="sm" onClick={() => navigate('/overview')}>
                Open Workspace
              </Button>
            ) : (
              <>
                <Link
                  to="/auth"
                  className="text-xs sm:text-sm font-medium text-[#102A33] px-2 sm:px-2.5 py-1.5 rounded-md hover:bg-[#EDF3F1] whitespace-nowrap transition-colors"
                >
                  Sign in
                </Link>
                <Button
                  size="sm"
                  onClick={() => navigate('/auth?mode=signup')}
                  className="whitespace-nowrap"
                >
                  Get started
                </Button>
              </>
            )}
          </nav>
        </div>
      </header>

      <main className="flex-1">
        {/* Hero Section with Contained Ambient Glow */}
        <section className="relative overflow-hidden">
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-0 overflow-hidden"
          >
            <div className="absolute -top-24 left-1/4 h-72 w-72 rounded-full bg-[#006C60]/8 blur-3xl" />
            <div className="absolute top-12 right-1/6 h-80 w-80 rounded-full bg-[#315AC3]/8 blur-3xl" />
          </div>

          <div className="relative mx-auto max-w-6xl px-4 sm:px-6 py-10 sm:py-16">
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 lg:gap-10 items-start">
              <div className="lg:col-span-6 space-y-5 animate-sm-fade-up">
                <div className="inline-flex items-center gap-2 rounded-full border border-[#B2DDD6] bg-[#E6F4F2] px-3 py-1 text-xs font-medium text-[#00554B]">
                  <TrendingUp className="h-3.5 w-3.5" aria-hidden="true" />
                  Deterministic Forecasting &amp; Budgeted Replenishment
                </div>

                <h1 className="text-3xl sm:text-4xl lg:text-[42px] font-bold tracking-tight text-[#102A33] leading-[1.12]">
                  What should you reorder this week?
                </h1>

                <p className="text-base sm:text-lg text-[#25434D] leading-relaxed max-w-2xl">
                  Turn daily sales history, warehouse stock snapshots, supplier lead times, and cash
                  caps into an auditable purchase plan — with day-by-day stockout ledgers, MOQ &amp;
                  pack rounding, and rolling-origin accuracy checks.
                </p>

                <div className="flex flex-wrap items-center gap-3 pt-1">
                  <Button
                    size="lg"
                    onClick={() => navigate(session ? '/overview' : '/auth?mode=signup')}
                  >
                    Build purchase plan
                    <ArrowRight className="h-4 w-4" aria-hidden="true" />
                  </Button>
                  <Button
                    size="lg"
                    variant="outline"
                    onClick={() => navigate('/sample/overview')}
                  >
                    <Store className="h-4 w-4 text-[#315AC3]" aria-hidden="true" />
                    Explore sample store
                  </Button>
                </div>

                <div className="flex items-start gap-2.5 pt-2 text-xs text-[#415B63] max-w-xl">
                  <Lock className="h-4 w-4 text-[#006C60] shrink-0 mt-0.5" aria-hidden="true" />
                  <span>
                    <strong className="text-[#102A33]">Privacy &amp; tenant isolation:</strong>{' '}
                    Your workspace runs under PostgreSQL row-level isolation and private object
                    storage. Forecasting and HiGHS optimization run strictly on reproducible
                    numerical models — never sent to external LLM APIs.
                  </span>
                </div>
              </div>

              {/* Right Column: Live Interactive Decision Sandbox + 3-Step Architecture */}
              <div className="lg:col-span-6 space-y-4">
                <StaggerItem index={1}>
                  <Card className="p-5 bg-white/95 space-y-4 border-[#BACBC6]">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-[#00554B]">
                        <Sparkles className="h-3.5 w-3.5 text-[#006C60]" />
                        Interactive Decision Sandbox
                      </div>
                      <Badge tone="blue">Live Sample Optimizer</Badge>
                    </div>

                    <div className="flex flex-wrap gap-1.5" role="group" aria-label="Sample scenario presets">
                      {HERO_SANDBOX_PRESETS.map((preset) => {
                        const isActive = preset.id === activePresetId;
                        return (
                          <button
                            key={preset.id}
                            type="button"
                            onClick={() => setActivePresetId(preset.id)}
                            className={cn(
                              'rounded-lg px-3 py-1.5 text-xs font-medium border transition-all cursor-pointer',
                              isActive
                                ? 'bg-[#102A33] text-white border-[#102A33]'
                                : 'bg-[#F5F8F7] text-[#25434D] border-[#D5E0DD] hover:bg-[#EDF3F1]'
                            )}
                          >
                            {preset.label}
                          </button>
                        );
                      })}
                    </div>

                    <p className="text-xs text-[#415B63]">{activePreset.summaryNote}</p>

                    {simPlan ? (
                      <div className="space-y-3">
                        <div className="grid grid-cols-3 gap-2.5 text-xs tabular-nums">
                          <div className="rounded-lg border border-[#EDF3F1] bg-[#FAFDFC] p-2.5">
                            <span className="text-[#415B63] block">Funded Spend</span>
                            <strong className="text-sm sm:text-base text-[#006C60]">
                              <AnimatedNumber
                                value={simPlan.totals.funded_cost_minor}
                                formatter={(v) =>
                                  formatMoneyMinor(Math.round(v), simPlan.currency)
                                }
                              />
                            </strong>
                          </div>
                          <div className="rounded-lg border border-[#EDF3F1] bg-[#FAFDFC] p-2.5">
                            <span className="text-[#415B63] block">Deferred SKUs</span>
                            <strong className="text-sm sm:text-base text-[#875000]">
                              <AnimatedNumber
                                value={simPlan.totals.deferred_lines}
                                formatter={(v) => `${Math.round(v)}`}
                              />
                            </strong>
                          </div>
                          <div className="rounded-lg border border-[#EDF3F1] bg-[#FAFDFC] p-2.5">
                            <span className="text-[#415B63] block">Expedite Risk</span>
                            <strong className="text-sm sm:text-base text-[#B32635]">
                              <AnimatedNumber
                                value={simPlan.totals.expedite_lines}
                                formatter={(v) => `${Math.round(v)}`}
                              />
                            </strong>
                          </div>
                        </div>

                        <div className="space-y-1.5 text-xs tabular-nums">
                          <div className="flex items-center justify-between text-[#25434D]">
                            <span>Unconstrained need funded</span>
                            <span className="font-semibold">
                              {fundedSharePct}% (
                              {formatMoneyMinor(
                                simPlan.totals.unconstrained_cost_minor,
                                simPlan.currency
                              )}{' '}
                              ideal)
                            </span>
                          </div>
                          <AnimatedMeter
                            pct={fundedSharePct}
                            tone={simPlan.totals.deferred_lines > 0 ? 'blue' : 'teal'}
                            ariaLabel="Share of unconstrained order value funded"
                          />
                        </div>
                      </div>
                    ) : (
                      <div className="rounded-lg border border-[#EDF3F1] bg-[#FAFDFC] p-3 text-xs text-[#415B63]">
                        {sandboxQuery.isFetching
                          ? 'Running deterministic MILP sample simulation...'
                          : 'Open Sample Store to interact with the full multi-warehouse MILP optimizer.'}
                      </div>
                    )}

                    <div className="pt-1 flex items-center justify-between gap-2 border-t border-[#EDF3F1]">
                      <span className="text-[11px] text-[#415B63]">
                        {simPlan ? `Solver: ${simPlan.solver_used}` : 'HiGHS MILP + Greedy fallback'}
                      </span>
                      <Link
                        to={activePreset.plannerUrl}
                        className="inline-flex items-center gap-1 text-xs font-semibold text-[#006C60] hover:underline"
                      >
                        Open full scenario in Sample Planner
                        <ArrowRight className="h-3.5 w-3.5" />
                      </Link>
                    </div>
                  </Card>
                </StaggerItem>

                <StaggerItem index={2}>
                  <Card className="p-5 bg-white space-y-3.5">
                    <div className="text-xs font-semibold uppercase tracking-wider text-[#415B63]">
                      How StockMind Computes Every Order
                    </div>
                    <ol className="space-y-3 text-sm">
                      <li className="flex items-start gap-3">
                        <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-[#E6F4F2] text-xs font-semibold text-[#00554B] tabular-nums">
                          1
                        </span>
                        <div>
                          <div className="font-semibold text-[#102A33]">
                            Leakage-free P10 / P50 / P90 demand
                          </div>
                          <p className="text-xs text-[#415B63] mt-0.5">
                            Evaluates ETS, Croston-SBA, TSB, and seasonal baselines strictly up to
                            your cutoff date, adjusting for India calendar holidays when enabled.
                          </p>
                        </div>
                      </li>
                      <li className="flex items-start gap-3">
                        <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-[#EBF0FA] text-xs font-semibold text-[#24479E] tabular-nums">
                          2
                        </span>
                        <div>
                          <div className="font-semibold text-[#102A33]">
                            Day-by-day protection ledger (L + R)
                          </div>
                          <p className="text-xs text-[#415B63] mt-0.5">
                            Separates eligible inbound POs from late receipts, flags interim
                            shortfalls before delivery, and honors pack sizes &amp; MOQs.
                          </p>
                        </div>
                      </li>
                      <li className="flex items-start gap-3">
                        <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-[#EDF3F1] text-xs font-semibold text-[#102A33] tabular-nums">
                          3
                        </span>
                        <div>
                          <div className="font-semibold text-[#102A33]">
                            Budget-constrained MILP &amp; approval workflow
                          </div>
                          <p className="text-xs text-[#415B63] mt-0.5">
                            Allocates scarce cash via HiGHS solver with supplier min-spend checks,
                            reason-tracked overrides, optimistic locking, and CSV/XLSX/PDF exports.
                          </p>
                        </div>
                      </li>
                    </ol>
                  </Card>
                </StaggerItem>
              </div>
            </div>
          </div>
        </section>

        {/* Verified Benchmark Proof Bar */}
        <section className="border-y border-[#D5E0DD] bg-white">
          <div className="mx-auto max-w-6xl px-4 sm:px-6 py-8">
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
              {BENCHMARK_PROOF.map((stat, idx) => (
                <StaggerItem key={stat.label} index={idx}>
                  <div className="rounded-xl border border-[#EDF3F1] bg-[#FAFDFC] p-4 h-full">
                    <div className="text-xl sm:text-2xl font-bold tracking-tight text-[#102A33] tabular-nums">
                      {stat.value}
                    </div>
                    <div className="mt-1 text-xs font-semibold text-[#00554B]">{stat.label}</div>
                    <p className="mt-1 text-[11px] text-[#415B63] leading-snug">{stat.detail}</p>
                  </div>
                </StaggerItem>
              ))}
            </div>
          </div>
        </section>

        {/* Interactive Day-by-Day Closing Ledger vs Naive Period Sum */}
        <section className="mx-auto max-w-6xl px-4 sm:px-6 py-12">
          <Card className="p-5 sm:p-6">
            <div className="flex flex-wrap items-start justify-between gap-4 pb-4 border-b border-[#EDF3F1]">
              <div className="space-y-1 max-w-2xl">
                <div className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#875000]">
                  <AlertTriangle className="h-3.5 w-3.5" />
                  Why Period Sums Miss Interim Stockouts (Golden Case 08)
                </div>
                <h2 className="text-lg sm:text-xl font-semibold text-[#102A33]">
                  Opening 30 units · Demand 10/day · PO of 50 arriving Day 6
                </h2>
                <p className="text-xs text-[#415B63]">
                  Aggregate period math looks healthy (+10 ending buffer), hiding the 20-unit
                  stockout on Days 4–5 before the shipment lands.
                </p>
              </div>

              <div className="flex items-center gap-1.5 rounded-lg bg-[#EDF3F1] p-1 border border-[#D5E0DD]">
                <button
                  type="button"
                  onClick={() => setLedgerViewMode('daily')}
                  className={cn(
                    'px-3 py-1.5 rounded-md text-xs font-medium transition-colors cursor-pointer',
                    ledgerViewMode === 'daily'
                      ? 'bg-white text-[#102A33] shadow-xs'
                      : 'text-[#415B63] hover:text-[#102A33]'
                  )}
                >
                  Daily Ledger (StockMind)
                </button>
                <button
                  type="button"
                  onClick={() => setLedgerViewMode('naive')}
                  className={cn(
                    'px-3 py-1.5 rounded-md text-xs font-medium transition-colors cursor-pointer',
                    ledgerViewMode === 'naive'
                      ? 'bg-white text-[#102A33] shadow-xs'
                      : 'text-[#415B63] hover:text-[#102A33]'
                  )}
                >
                  Naive Period Sum
                </button>
              </div>
            </div>

            {ledgerViewMode === 'daily' ? (
              <div className="pt-5 space-y-3">
                <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-2.5 text-xs tabular-nums">
                  {GOLDEN_LEDGER_DAYS.map((row) => {
                    const isShort = row.close < 0;
                    return (
                      <div
                        key={row.day}
                        className={cn(
                          'rounded-lg border p-3 space-y-1.5 transition-colors',
                          isShort
                            ? 'border-[#F1BCC2] bg-[#FCECEF]'
                            : row.receipt > 0
                              ? 'border-[#B2DDD6] bg-[#E6F4F2]'
                              : 'border-[#D5E0DD] bg-[#FAFDFC]'
                        )}
                      >
                        <div className="flex items-center justify-between font-semibold">
                          <span>Day {row.day}</span>
                          {row.receipt > 0 && (
                            <span className="text-[#006C60]">+{row.receipt} PO</span>
                          )}
                          {isShort && <span className="text-[#B32635]">Short</span>}
                        </div>
                        <div className="text-[11px] text-[#415B63]">
                          Open {row.open} · Demand {row.demand}
                        </div>
                        <div
                          className={cn(
                            'text-sm font-bold',
                            isShort ? 'text-[#B32635]' : 'text-[#102A33]'
                          )}
                        >
                          Close: {row.close}
                        </div>
                      </div>
                    );
                  })}
                </div>
                <div className="text-xs text-[#B32635] font-medium">
                  StockMind catches the 20 uncovered units across Days 4–5 and raises{' '}
                  <code className="font-mono">expedite_or_transfer</code> immediately.
                </div>
              </div>
            ) : (
              <div className="pt-5">
                <div className="rounded-xl border border-[#F0D3A0] bg-[#FDF3E3] p-4 text-xs text-[#875000] space-y-1.5 tabular-nums">
                  <div className="font-semibold text-sm">
                    Naive Period Equation: 30 (Opening) + 50 (PO) − 70 (7d Demand) = +10 Closing
                  </div>
                  <p className="text-[#25434D]">
                    Because naive spreadsheets only sum totals at Day 7, they report zero stockout
                    risk and schedule zero expedite action — leaving shelves empty on Days 4 &amp; 5.
                  </p>
                </div>
              </div>
            )}
          </Card>
        </section>

        {/* Honest Data Prerequisites */}
        <section className="border-t border-[#D5E0DD] bg-white py-12">
          <div className="mx-auto max-w-6xl px-4 sm:px-6 space-y-6">
            <div className="flex flex-wrap items-end justify-between gap-4">
              <div>
                <h2 className="text-xl font-semibold text-[#102A33]">
                  Honest data prerequisites before approving a plan
                </h2>
                <p className="mt-1 text-sm text-[#415B63]">
                  StockMind refuses to invent missing unit costs or silently hide stale snapshots.
                  Prepare these four datasets or start with our CSV/XLSX templates.
                </p>
              </div>
              <div className="flex items-center gap-2 text-xs font-medium text-[#006C60]">
                <FileSpreadsheet className="h-4 w-4" aria-hidden="true" />
                Ready-to-fill CSV &amp; Excel templates inside Imports
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {PREREQUISITES.map((item) => (
                <Card key={item.title} className="p-4 bg-[#FAFDFC] flex items-start gap-3">
                  <CheckCircle2
                    className="h-5 w-5 text-[#006C60] shrink-0 mt-0.5"
                    aria-hidden="true"
                  />
                  <div>
                    <h3 className="text-sm font-semibold text-[#102A33]">{item.title}</h3>
                    <p className="text-xs text-[#415B63] mt-1 leading-relaxed">{item.detail}</p>
                  </div>
                </Card>
              ))}
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 pt-2">
              <div className="rounded-xl border border-[#D5E0DD] p-4 flex items-start gap-3">
                <Database className="h-5 w-5 text-[#315AC3] shrink-0 mt-0.5" aria-hidden="true" />
                <div className="text-xs text-[#415B63] leading-relaxed">
                  <strong className="text-[#102A33]">Multi-currency &amp; unit integrity:</strong>{' '}
                  Each workspace operates in one explicit ISO-4217 currency (INR with{' '}
                  <code className="font-mono">en-IN</code> grouping, GBP, or USD) and converts
                  supplier purchase packs to base units cleanly.
                </div>
              </div>
              <div className="rounded-xl border border-[#D5E0DD] p-4 flex items-start gap-3">
                <ShieldCheck
                  className="h-5 w-5 text-[#006C60] shrink-0 mt-0.5"
                  aria-hidden="true"
                />
                <div className="text-xs text-[#415B63] leading-relaxed">
                  <strong className="text-[#102A33]">Role-based governance:</strong> Separate
                  Owner, Planner, Approver, and Viewer permissions with optional two-person review
                  before releasing purchase orders.
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* Team Playbooks & FAQ */}
        <section className="border-t border-[#D5E0DD] bg-[#F5F8F7] py-12">
          <div className="mx-auto max-w-6xl px-4 sm:px-6 space-y-10">
            <div className="space-y-4">
              <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-[#415B63]">
                <Users className="h-4 w-4 text-[#006C60]" />
                Built for Multi-Role Supply Teams
              </div>
              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                {TEAM_PLAYBOOKS.map((pb) => {
                  const Icon = pb.icon;
                  return (
                    <Card key={pb.role} className="p-5 space-y-3">
                      <div className="flex items-center gap-2.5">
                        <span
                          className={cn(
                            'inline-flex h-8 w-8 items-center justify-center rounded-lg',
                            pb.tone
                          )}
                        >
                          <Icon className="h-4 w-4" aria-hidden="true" />
                        </span>
                        <h3 className="text-sm font-semibold text-[#102A33]">{pb.role}</h3>
                      </div>
                      <ul className="space-y-2 text-xs text-[#415B63] leading-relaxed list-disc pl-4">
                        {pb.points.map((pt) => (
                          <li key={pt}>{pt}</li>
                        ))}
                      </ul>
                    </Card>
                  );
                })}
              </div>
            </div>

            <div className="space-y-3">
              <h2 className="text-lg font-semibold text-[#102A33]">
                Operational Safeguards &amp; FAQ
              </h2>
              <div className="space-y-2">
                {FAQ_ITEMS.map((item) => {
                  const isOpen = openFaqId === item.id;
                  return (
                    <Card key={item.id} className="overflow-hidden">
                      <button
                        type="button"
                        aria-expanded={isOpen}
                        onClick={() => setOpenFaqId(isOpen ? '' : item.id)}
                        className="w-full px-4 py-3.5 text-left flex items-center justify-between gap-3 cursor-pointer hover:bg-[#FAFDFC]"
                      >
                        <span className="text-sm font-medium text-[#102A33]">{item.q}</span>
                        <ChevronDown
                          className={cn(
                            'h-4 w-4 text-[#415B63] shrink-0 transition-transform duration-200',
                            isOpen && 'rotate-180'
                          )}
                        />
                      </button>
                      {isOpen && (
                        <div className="px-4 pb-4 text-xs text-[#415B63] leading-relaxed border-t border-[#EDF3F1] pt-3 animate-sm-fade-up">
                          {item.a}
                        </div>
                      )}
                    </Card>
                  );
                })}
              </div>
            </div>
          </div>
        </section>
      </main>

      <footer className="border-t border-[#D5E0DD] bg-white py-6 px-4 sm:px-6 text-xs text-[#415B63]">
        <div className="mx-auto max-w-6xl flex flex-wrap items-center justify-between gap-2">
          <span>StockMind — AI Inventory Intelligence</span>
          <div className="flex items-center gap-4">
            <Link to="/sample/overview" className="hover:text-[#102A33]">
              Sample Store
            </Link>
            <Link to="/auth" className="hover:text-[#102A33]">
              Sign In
            </Link>
          </div>
        </div>
      </footer>
    </div>
  );
}
