import { Link, useNavigate } from 'react-router-dom';
import {
  ArrowRight,
  CheckCircle2,
  Database,
  FileSpreadsheet,
  Lock,
  ShieldCheck,
  Store,
  TrendingUp,
} from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { BrandLockup } from '../components/BrandMark';
import { Button } from '../components/ui/Button';
import { Card } from '../components/ui/Card';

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

export function HomePage() {
  const { session } = useAuth();
  const navigate = useNavigate();

  return (
    <div className="min-h-screen bg-[#F5F8F7] text-[#102A33] flex flex-col">
      <header className="border-b border-[#D5E0DD] bg-white">
        <div className="mx-auto max-w-6xl px-3 sm:px-6 h-16 flex items-center justify-between gap-2 sm:gap-4">
          <Link to="/" aria-label="StockMind home" className="shrink-0">
            <BrandLockup />
          </Link>
          <nav className="flex items-center gap-1.5 sm:gap-3">
            <Link
              to="/sample/overview"
              className="hidden sm:inline-flex text-sm font-medium text-[#25434D] hover:text-[#102A33] px-2.5 py-1.5 rounded-md hover:bg-[#EDF3F1]"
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
                  className="text-xs sm:text-sm font-medium text-[#102A33] px-2 sm:px-2.5 py-1.5 rounded-md hover:bg-[#EDF3F1] whitespace-nowrap"
                >
                  Sign in
                </Link>
                <Button size="sm" onClick={() => navigate('/auth?mode=signup')} className="whitespace-nowrap">
                  Get started
                </Button>
              </>
            )}
          </nav>
        </div>
      </header>

      <main className="flex-1">
        {/* Hero */}
        <section className="mx-auto max-w-6xl px-4 sm:px-6 py-12 sm:py-16">
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 lg:gap-10 items-center">
            <div className="lg:col-span-7 space-y-5">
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
                  <strong className="text-[#102A33]">Privacy &amp; tenant isolation:</strong> Your
                  workspace runs under PostgreSQL row-level isolation and private object storage.
                  Forecasting and HiGHS optimization run strictly on reproducible numerical models
                  — never sent to external LLM APIs.
                </span>
              </div>
            </div>

            {/* Architecture Walkthrough Card (Conceptual, Zero Fake Telemetry) */}
            <div className="lg:col-span-5">
              <Card className="p-5 sm:p-6 bg-white space-y-4">
                <div className="text-xs font-semibold uppercase tracking-wider text-[#415B63]">
                  How StockMind Computes Every Order
                </div>
                <ol className="space-y-3.5 text-sm">
                  <li className="flex items-start gap-3">
                    <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-[#E6F4F2] text-xs font-semibold text-[#00554B] tabular-nums">
                      1
                    </span>
                    <div>
                      <div className="font-semibold text-[#102A33]">
                        Leakage-free P10 / P50 / P90 demand
                      </div>
                      <p className="text-xs text-[#415B63] mt-0.5">
                        Evaluates ETS, Croston-SBA, TSB, and seasonal baselines strictly up to your
                        cutoff date, adjusting for India calendar holidays when enabled.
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
                        Separates eligible inbound POs from late receipts, flags interim shortfalls
                        before delivery, and honors pack sizes &amp; MOQs.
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
            </div>
          </div>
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
      </main>

      <footer className="border-t border-[#D5E0DD] bg-[#F5F8F7] py-6 px-4 sm:px-6 text-xs text-[#415B63]">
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
