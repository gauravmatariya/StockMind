import React from 'react';
import { BrowserRouter, Link, Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AuthProvider, useAuth } from './contexts/AuthContext';
import { AppShell } from './components/AppShell';
import { BrandLockup } from './components/BrandMark';
import { WorkspaceWizard } from './components/WorkspaceWizard';
import { Button } from './components/ui/Button';
import { ErrorBanner } from './components/ui/DataState';
import { PageSkeleton } from './components/ui/Skeleton';
import { ToastProvider } from './components/ui/Toast';
import { AlertsPage } from './pages/AlertsPage';
import { AuthPage, InvitePage, RecoveryPage } from './pages/AuthPage';
import { ForecastLabPage } from './pages/ForecastLabPage';
import { HomePage } from './pages/HomePage';
import { ImportsPage } from './pages/ImportsPage';
import { InventoryPage } from './pages/InventoryPage';
import { OverviewPage } from './pages/OverviewPage';
import { PlannerPage } from './pages/PlannerPage';
import { SettingsPage } from './pages/SettingsPage';
import { SkuDetailPage } from './pages/SkuDetailPage';
import { SuppliersPage } from './pages/SuppliersPage';

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      refetchOnWindowFocus: false,
      retry: 1,
    },
  },
});

function RequireWorkspace({ children }: { children: React.ReactNode }) {
  const { authReady, session, meLoading, meError, me, workspaces, refreshMe, signOut } =
    useAuth();
  const location = useLocation();

  if (!authReady || meLoading) {
    return (
      <div className="min-h-screen bg-[#F5F8F7] p-6 max-w-6xl mx-auto">
        <PageSkeleton rows={5} />
      </div>
    );
  }

  if (!session) {
    const next = `${location.pathname}${location.search}`;
    return <Navigate to={`/auth?next=${encodeURIComponent(next)}`} replace />;
  }

  if (meError) {
    return (
      <div className="min-h-screen bg-[#F5F8F7] flex flex-col">
        <header className="border-b border-[#D5E0DD] bg-white px-6 h-14 flex items-center justify-between">
          <BrandLockup />
          <Button variant="ghost" size="sm" onClick={() => void signOut()}>
            Sign out
          </Button>
        </header>
        <div className="max-w-2xl w-full mx-auto p-6 space-y-4">
          <ErrorBanner
            error={meError}
            title="Could not load workspace profile"
            onRetry={() => void refreshMe()}
          />
          <div className="flex gap-2">
            <Link to="/sample/overview">
              <Button variant="outline">Explore sample store</Button>
            </Link>
          </div>
        </div>
      </div>
    );
  }

  if (me && workspaces.length === 0) {
    return <WorkspaceWizard />;
  }

  return <AppShell>{children}</AppShell>;
}

function NotFoundPage() {
  return (
    <div className="min-h-screen bg-[#F5F8F7] flex flex-col items-center justify-center p-6 text-center space-y-4">
      <BrandLockup />
      <h1 className="text-2xl font-semibold text-[#102A33]">Page not found</h1>
      <p className="text-sm text-[#415B63] max-w-md">
        The requested StockMind route does not exist. Return to the home walkthrough or open the
        sample store.
      </p>
      <div className="flex gap-3">
        <Link to="/">
          <Button>Home</Button>
        </Link>
        <Link to="/sample/overview">
          <Button variant="outline">Explore sample store</Button>
        </Link>
      </div>
    </div>
  );
}

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <ToastProvider>
          <BrowserRouter>
            <Routes>
              {/* Public / Auth Routes */}
              <Route path="/" element={<HomePage />} />
              <Route path="/auth" element={<AuthPage />} />
              <Route path="/auth/recovery" element={<RecoveryPage />} />
              <Route path="/invite" element={<InvitePage />} />

              {/* Isolated Sample Store Mode */}
              <Route path="/sample" element={<Navigate to="/sample/overview" replace />} />
              <Route
                path="/sample/overview"
                element={
                  <AppShell isSampleMode>
                    <OverviewPage isSampleMode />
                  </AppShell>
                }
              />
              <Route
                path="/sample/inventory"
                element={
                  <AppShell isSampleMode>
                    <InventoryPage isSampleMode />
                  </AppShell>
                }
              />
              <Route
                path="/sample/inventory/:sku"
                element={
                  <AppShell isSampleMode>
                    <SkuDetailPage isSampleMode />
                  </AppShell>
                }
              />
              <Route
                path="/sample/forecast-lab"
                element={
                  <AppShell isSampleMode>
                    <ForecastLabPage isSampleMode />
                  </AppShell>
                }
              />
              <Route
                path="/sample/planner"
                element={
                  <AppShell isSampleMode>
                    <PlannerPage isSampleMode />
                  </AppShell>
                }
              />
              <Route
                path="/sample/suppliers"
                element={
                  <AppShell isSampleMode>
                    <SuppliersPage isSampleMode />
                  </AppShell>
                }
              />

              {/* Authenticated Workspace Routes */}
              <Route
                path="/overview"
                element={
                  <RequireWorkspace>
                    <OverviewPage />
                  </RequireWorkspace>
                }
              />
              <Route
                path="/inventory"
                element={
                  <RequireWorkspace>
                    <InventoryPage />
                  </RequireWorkspace>
                }
              />
              <Route
                path="/inventory/:sku"
                element={
                  <RequireWorkspace>
                    <SkuDetailPage />
                  </RequireWorkspace>
                }
              />
              <Route
                path="/forecast-lab"
                element={
                  <RequireWorkspace>
                    <ForecastLabPage />
                  </RequireWorkspace>
                }
              />
              <Route
                path="/planner"
                element={
                  <RequireWorkspace>
                    <PlannerPage />
                  </RequireWorkspace>
                }
              />
              <Route
                path="/suppliers"
                element={
                  <RequireWorkspace>
                    <SuppliersPage />
                  </RequireWorkspace>
                }
              />
              <Route
                path="/imports"
                element={
                  <RequireWorkspace>
                    <ImportsPage />
                  </RequireWorkspace>
                }
              />
              <Route
                path="/alerts"
                element={
                  <RequireWorkspace>
                    <AlertsPage />
                  </RequireWorkspace>
                }
              />
              <Route
                path="/settings"
                element={
                  <RequireWorkspace>
                    <SettingsPage />
                  </RequireWorkspace>
                }
              />

              <Route path="*" element={<NotFoundPage />} />
            </Routes>
          </BrowserRouter>
        </ToastProvider>
      </AuthProvider>
    </QueryClientProvider>
  );
}

export default App;
