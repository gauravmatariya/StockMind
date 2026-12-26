import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import type { Session } from '@supabase/supabase-js';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  apiFetch,
  getStoredWorkspaceId,
  setStoredWorkspaceId,
  setUnauthorizedListener,
} from '../lib/api';
import { isSupabaseConfigured, supabase } from '../lib/supabase';
import type { MeResponse, Role, WorkspaceDetail, WorkspaceSummary } from '../types/api';

interface AuthContextValue {
  session: Session | null;
  authReady: boolean;
  isSupabaseConfigured: boolean;
  me: MeResponse | null;
  meLoading: boolean;
  meError: Error | null;
  activeWorkspace: WorkspaceDetail | null;
  workspaces: WorkspaceSummary[];
  role: Role | null;
  canExport: boolean;
  sessionExpired: boolean;
  isOnline: boolean;
  clearSessionExpired: () => void;
  selectWorkspace: (workspaceId: string) => void;
  refreshMe: () => Promise<void>;
  signOut: () => Promise<void>;
  revokeOtherSessions: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const queryClient = useQueryClient();
  const [session, setSession] = useState<Session | null>(null);
  const [authReady, setAuthReady] = useState<boolean>(!isSupabaseConfigured);
  const [sessionExpired, setSessionExpired] = useState<boolean>(false);
  const [isOnline, setIsOnline] = useState<boolean>(
    typeof navigator !== 'undefined' ? navigator.onLine : true
  );

  useEffect(() => {
    const onOnline = () => setIsOnline(true);
    const onOffline = () => setIsOnline(false);
    window.addEventListener('online', onOnline);
    window.addEventListener('offline', onOffline);
    return () => {
      window.removeEventListener('online', onOnline);
      window.removeEventListener('offline', onOffline);
    };
  }, []);

  useEffect(() => {
    setUnauthorizedListener(() => {
      setSessionExpired(true);
    });
    return () => setUnauthorizedListener(null);
  }, []);

  useEffect(() => {
    if (!supabase) {
      setAuthReady(true);
      return;
    }

    let mounted = true;
    supabase.auth.getSession().then(({ data }) => {
      if (!mounted) return;
      setSession(data.session ?? null);
      setAuthReady(true);
    });

    const { data: listener } = supabase.auth.onAuthStateChange((event, nextSession) => {
      setSession(nextSession ?? null);
      if (event === 'SIGNED_IN' || event === 'TOKEN_REFRESHED') {
        setSessionExpired(false);
        queryClient.invalidateQueries({ queryKey: ['me'] });
      }
      if (event === 'SIGNED_OUT') {
        setStoredWorkspaceId(null);
        queryClient.clear();
      }
    });

    return () => {
      mounted = false;
      listener.subscription.unsubscribe();
    };
  }, [queryClient]);

  const meQuery = useQuery<MeResponse, Error>({
    queryKey: ['me', session?.user?.id ?? 'anon'],
    queryFn: async () => {
      const data = await apiFetch<MeResponse>('/api/v1/me');
      if (data.active_workspace && !getStoredWorkspaceId()) {
        setStoredWorkspaceId(data.active_workspace.id);
      }
      return data;
    },
    enabled: Boolean(session?.access_token),
    retry: (failureCount, err) => {
      if ('status' in err && (err as { status?: number }).status === 401) return false;
      return failureCount < 2;
    },
  });

  const selectWorkspace = useCallback(
    (workspaceId: string) => {
      setStoredWorkspaceId(workspaceId);
      queryClient.invalidateQueries();
    },
    [queryClient]
  );

  const refreshMe = useCallback(async () => {
    await queryClient.invalidateQueries({ queryKey: ['me'] });
  }, [queryClient]);

  const signOut = useCallback(async () => {
    setStoredWorkspaceId(null);
    setSessionExpired(false);
    if (supabase) {
      await supabase.auth.signOut();
    }
    queryClient.clear();
  }, [queryClient]);

  const revokeOtherSessions = useCallback(async () => {
    await apiFetch('/api/v1/me/revoke-sessions', { method: 'POST' });
    if (supabase) {
      await supabase.auth.signOut({ scope: 'others' });
      await supabase.auth.refreshSession();
    }
    await queryClient.invalidateQueries({ queryKey: ['me'] });
  }, [queryClient]);

  const me = meQuery.data ?? null;

  return (
    <AuthContext.Provider
      value={{
        session,
        authReady,
        isSupabaseConfigured,
        me,
        meLoading: Boolean(session?.access_token) && meQuery.isLoading,
        meError: meQuery.error ?? null,
        activeWorkspace: me?.active_workspace ?? null,
        workspaces: me?.workspaces ?? [],
        role: me?.role ?? null,
        canExport: me?.can_export ?? false,
        sessionExpired,
        isOnline,
        clearSessionExpired: () => setSessionExpired(false),
        selectWorkspace,
        refreshMe,
        signOut,
        revokeOtherSessions,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error('useAuth must be used inside AuthProvider');
  }
  return ctx;
}
