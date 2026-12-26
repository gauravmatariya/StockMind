import React, { useEffect, useState } from 'react';
import { Link, NavLink, useLocation, useNavigate } from 'react-router-dom';
import {
  AlertTriangle,
  Bell,
  Calculator,
  ChevronLeft,
  ChevronRight,
  FlaskConical,
  LayoutDashboard,
  LogOut,
  Menu,
  Package,
  Settings,
  Store,
  Truck,
  Upload,
  WifiOff,
  X,
} from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { cn } from '../lib/format';
import { BrandLockup } from './BrandMark';
import { Badge, RoleBadge } from './ui/Badge';
import { Button } from './ui/Button';

interface NavItem {
  label: string;
  to: string;
  icon: React.ComponentType<{ className?: string }>;
  sampleSupported?: boolean;
}

const NAV_ITEMS: NavItem[] = [
  { label: 'Overview', to: '/overview', icon: LayoutDashboard, sampleSupported: true },
  { label: 'Inventory', to: '/inventory', icon: Package, sampleSupported: true },
  { label: 'Purchase Planner', to: '/planner', icon: Calculator, sampleSupported: true },
  { label: 'Forecast Lab', to: '/forecast-lab', icon: FlaskConical, sampleSupported: true },
  { label: 'Suppliers', to: '/suppliers', icon: Truck, sampleSupported: true },
  { label: 'Imports & Sync', to: '/imports', icon: Upload, sampleSupported: false },
  { label: 'Alerts', to: '/alerts', icon: Bell, sampleSupported: false },
  { label: 'Settings', to: '/settings', icon: Settings, sampleSupported: false },
];

const SIDEBAR_COLLAPSE_KEY = 'stockmind_sidebar_collapsed';

export function AppShell({
  children,
  isSampleMode = false,
}: {
  children: React.ReactNode;
  isSampleMode?: boolean;
}) {
  const {
    activeWorkspace,
    workspaces,
    selectWorkspace,
    role,
    me,
    session,
    isOnline,
    sessionExpired,
    clearSessionExpired,
    signOut,
  } = useAuth();

  const navigate = useNavigate();
  const location = useLocation();

  const [collapsed, setCollapsed] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem(SIDEBAR_COLLAPSE_KEY) === 'true';
    } catch {
      return false;
    }
  });
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  useEffect(() => {
    setMobileMenuOpen(false);
  }, [location.pathname, location.search]);

  const toggleCollapse = () => {
    setCollapsed((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem(SIDEBAR_COLLAPSE_KEY, String(next));
      } catch {
        // Ignore
      }
      return next;
    });
  };

  const visibleNavItems = isSampleMode
    ? NAV_ITEMS.filter((item) => item.sampleSupported).map((item) => ({
        ...item,
        to: `/sample${item.to}`,
      }))
    : NAV_ITEMS;

  const renderNavLinks = (isMobile: boolean) => (
    <nav aria-label="Primary navigation" className="flex-1 px-2.5 py-3 space-y-1">
      {visibleNavItems.map((item) => {
        const Icon = item.icon;
        return (
          <NavLink
            key={item.to}
            to={item.to}
            className={({ isActive }) =>
              cn(
                'flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors',
                isActive
                  ? 'bg-[#E6F4F2] text-[#00554B]'
                  : 'text-[#25434D] hover:bg-[#EDF3F1] hover:text-[#102A33]',
                !isMobile && collapsed && 'justify-center px-2'
              )
            }
            title={!isMobile && collapsed ? item.label : undefined}
          >
            <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
            {(isMobile || !collapsed) && <span className="truncate">{item.label}</span>}
          </NavLink>
        );
      })}
    </nav>
  );

  return (
    <div className="min-h-screen bg-[#F5F8F7] text-[#102A33] flex">
      {/* Desktop Sidebar */}
      <aside
        className={cn(
          'hidden lg:flex flex-col shrink-0 border-r border-[#D5E0DD] bg-white transition-[width] duration-150 sticky top-0 h-screen',
          collapsed ? 'w-[72px]' : 'w-[248px]'
        )}
      >
        <div className="h-14 px-3.5 border-b border-[#EDF3F1] flex items-center justify-between gap-2">
          <Link to={isSampleMode ? '/sample/overview' : '/overview'} className="min-w-0">
            <BrandLockup
              collapsed={collapsed}
              subtitle={isSampleMode ? 'Sample Mode' : activeWorkspace?.currency || 'INR'}
            />
          </Link>
          <button
            type="button"
            onClick={toggleCollapse}
            aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            className="rounded-md p-1.5 text-[#415B63] hover:bg-[#EDF3F1] hover:text-[#102A33] cursor-pointer"
          >
            {collapsed ? (
              <ChevronRight className="h-4 w-4" />
            ) : (
              <ChevronLeft className="h-4 w-4" />
            )}
          </button>
        </div>

        {!collapsed && !isSampleMode && activeWorkspace && (
          <div className="px-3.5 py-3 border-b border-[#EDF3F1] space-y-2">
            {workspaces.length > 1 ? (
              <label className="block">
                <span className="sr-only">Active workspace</span>
                <select
                  aria-label="Active workspace"
                  value={activeWorkspace.id}
                  onChange={(e) => selectWorkspace(e.target.value)}
                  className="w-full rounded-lg border border-[#D5E0DD] bg-[#F5F8F7] px-2.5 py-1.5 text-xs font-medium text-[#102A33]"
                >
                  {workspaces.map((ws) => (
                    <option key={ws.id} value={ws.id}>
                      {ws.name}
                    </option>
                  ))}
                </select>
              </label>
            ) : (
              <div className="text-xs font-semibold text-[#102A33] truncate">
                {activeWorkspace.name}
              </div>
            )}
            <div className="flex flex-wrap items-center gap-1.5">
              <RoleBadge role={role} />
              <Badge tone="neutral">{activeWorkspace.currency}</Badge>
            </div>
          </div>
        )}

        {!collapsed && isSampleMode && (
          <div className="px-3.5 py-3 border-b border-[#EDF3F1] space-y-1.5 bg-[#EBF0FA]/40">
            <div className="text-xs font-semibold text-[#24479E] flex items-center gap-1.5">
              <Store className="h-3.5 w-3.5 shrink-0" />
              Sample Indian Store
            </div>
            <p className="text-[11px] text-[#415B63] leading-snug">
              Simulated operations · INR · Asia/Kolkata
            </p>
          </div>
        )}

        {renderNavLinks(false)}

        <div className="border-t border-[#EDF3F1] p-3">
          {isSampleMode ? (
            !collapsed ? (
              <div className="space-y-2">
                <Button
                  variant="primary"
                  size="sm"
                  className="w-full"
                  onClick={() => navigate(session ? '/overview' : '/auth?mode=signup')}
                >
                  {session ? 'Back to workspace' : 'Create free workspace'}
                </Button>
                <Link
                  to="/"
                  className="block text-center text-xs text-[#415B63] hover:text-[#102A33]"
                >
                  Home walkthrough
                </Link>
              </div>
            ) : (
              <Button
                variant="primary"
                size="sm"
                className="w-full px-0"
                title={session ? 'Back to workspace' : 'Sign in'}
                onClick={() => navigate(session ? '/overview' : '/auth')}
              >
                <Store className="h-4 w-4" />
              </Button>
            )
          ) : (
            <div className={cn('flex items-center gap-2', collapsed && 'justify-center')}>
              {!collapsed && (
                <div className="min-w-0 flex-1">
                  <div className="text-xs font-medium text-[#102A33] truncate">
                    {me?.user.full_name || me?.user.email || 'Signed in'}
                  </div>
                  <div className="text-[11px] text-[#415B63] truncate">{me?.user.email}</div>
                </div>
              )}
              <button
                type="button"
                onClick={() => {
                  void signOut().then(() => navigate('/auth'));
                }}
                aria-label="Sign out"
                title="Sign out"
                className="rounded-md p-1.5 text-[#415B63] hover:bg-[#FCECEF] hover:text-[#B32635] cursor-pointer"
              >
                <LogOut className="h-4 w-4" />
              </button>
            </div>
          )}
        </div>
      </aside>

      {/* Mobile Navigation Drawer */}
      {mobileMenuOpen && (
        <div className="fixed inset-0 z-50 lg:hidden flex">
          <div
            className="fixed inset-0 bg-[#102A33]/40"
            onClick={() => setMobileMenuOpen(false)}
            aria-hidden="true"
          />
          <div className="relative z-10 w-72 max-w-[85vw] bg-white h-full border-r border-[#D5E0DD] flex flex-col shadow-xl">
            <div className="h-14 px-4 border-b border-[#EDF3F1] flex items-center justify-between">
              <BrandLockup subtitle={isSampleMode ? 'Sample Mode' : activeWorkspace?.currency} />
              <button
                type="button"
                aria-label="Close navigation menu"
                onClick={() => setMobileMenuOpen(false)}
                className="rounded-md p-1.5 text-[#415B63] hover:bg-[#EDF3F1]"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            {!isSampleMode && activeWorkspace && (
              <div className="px-4 py-3 border-b border-[#EDF3F1] space-y-2">
                <div className="text-xs font-semibold text-[#102A33]">{activeWorkspace.name}</div>
                <div className="flex items-center gap-1.5">
                  <RoleBadge role={role} />
                  <Badge tone="neutral">{activeWorkspace.currency}</Badge>
                </div>
              </div>
            )}

            {renderNavLinks(true)}

            <div className="border-t border-[#EDF3F1] p-4 space-y-2">
              {isSampleMode ? (
                <Button
                  className="w-full"
                  onClick={() => navigate(session ? '/overview' : '/auth?mode=signup')}
                >
                  {session ? 'Go to my workspace' : 'Build your purchase plan'}
                </Button>
              ) : (
                <Button
                  variant="outline"
                  className="w-full"
                  onClick={() => {
                    void signOut().then(() => navigate('/auth'));
                  }}
                >
                  <LogOut className="h-4 w-4" />
                  Sign out
                </Button>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Main Content Column */}
      <div className="flex-1 min-w-0 flex flex-col">
        {/* Sample Store Banner */}
        {isSampleMode && (
          <div className="bg-[#102A33] text-white px-4 sm:px-6 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="flex items-center gap-2 min-w-0">
              <Badge tone="blue" className="bg-[#315AC3] text-white border-[#315AC3]">
                Sample Store
              </Badge>
              <span className="font-medium truncate">
                Sample Indian Store — Simulated Operations · Isolated from tenant databases
              </span>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              <Link
                to={session ? '/overview' : '/auth?mode=signup'}
                className="rounded-md bg-[#006C60] hover:bg-[#008273] px-2.5 py-1 font-medium text-white transition-colors"
              >
                {session ? 'Open my workspace' : 'Use my own data'}
              </Link>
            </div>
          </div>
        )}

        {/* Offline Banner */}
        {!isOnline && (
          <div
            role="status"
            className="bg-[#FDF3E3] border-b border-[#F0D3A0] px-4 sm:px-6 py-2 flex items-center gap-2 text-xs font-medium text-[#875000]"
          >
            <WifiOff className="h-4 w-4 shrink-0" />
            Offline mode detected. Live API mutations and refreshes are paused until connection
            resumes.
          </div>
        )}

        {/* Expired Session Prompt */}
        {sessionExpired && !isSampleMode && (
          <div
            role="alert"
            className="bg-[#FCECEF] border-b border-[#F1BCC2] px-4 sm:px-6 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs text-[#B32635]"
          >
            <div className="flex items-center gap-2 font-medium">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              Your session expired or was revoked from another device. Please sign in again.
            </div>
            <div className="flex items-center gap-2">
              <Button
                size="sm"
                variant="danger"
                onClick={() => {
                  clearSessionExpired();
                  void signOut().then(() => navigate('/auth?reason=session_expired'));
                }}
              >
                Sign in again
              </Button>
            </div>
          </div>
        )}

        {/* Mobile Top Bar */}
        <header className="lg:hidden sticky top-0 z-30 h-14 bg-white border-b border-[#D5E0DD] px-4 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 min-w-0">
            <button
              type="button"
              aria-label="Open navigation menu"
              onClick={() => setMobileMenuOpen(true)}
              className="rounded-md p-1.5 text-[#102A33] hover:bg-[#EDF3F1] -ml-1.5"
            >
              <Menu className="h-5 w-5" />
            </button>
            <BrandLockup
              subtitle={isSampleMode ? 'Sample Mode' : activeWorkspace?.name || 'StockMind'}
            />
          </div>
          <div className="flex items-center gap-1.5 shrink-0">
            {!isSampleMode && activeWorkspace && <Badge tone="neutral">{activeWorkspace.currency}</Badge>}
            {!isSampleMode && role && <RoleBadge role={role} />}
          </div>
        </header>

        <main className="flex-1 w-full max-w-[1440px] mx-auto px-4 sm:px-6 py-5 sm:py-6">
          {children}
        </main>
      </div>
    </div>
  );
}
