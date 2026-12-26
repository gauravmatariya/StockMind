import React, { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Check,
  Copy,
  KeyRound,
  Plus,
  ShieldCheck,
  Trash2,
  UserPlus,
} from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { apiFetch } from '../lib/api';
import { formatDateTime } from '../lib/format';
import type {
  AuditResponse,
  CreateInviteResponse,
  CreateWorkspaceResponse,
  MembersResponse,
  Role,
} from '../types/api';
import { Badge, RoleBadge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { Card, CardHeader } from '../components/ui/Card';
import { ErrorBanner } from '../components/ui/DataState';
import { Dialog, DialogContent, DialogTrigger } from '../components/ui/Dialog';
import { Input, Label, Select } from '../components/ui/Select';
import { PageSkeleton } from '../components/ui/Skeleton';
import { useToast } from '../components/ui/Toast';

export function SettingsPage() {
  const {
    activeWorkspace,
    workspaces,
    selectWorkspace,
    role,
    canExport,
    me,
    refreshMe,
    revokeOtherSessions,
  } = useAuth();
  const queryClient = useQueryClient();
  const { toast } = useToast();

  const isOwner = role === 'owner';
  const orgId = activeWorkspace?.id ?? '';

  // Workspace Settings form state
  const [wsName, setWsName] = useState(activeWorkspace?.name ?? '');
  const [reviewDays, setReviewDays] = useState(
    String(activeWorkspace?.review_interval_days ?? 7)
  );
  const [serviceTarget, setServiceTarget] = useState(
    String(activeWorkspace?.service_level_target ?? 0.95)
  );
  const [twoPersonReview, setTwoPersonReview] = useState(
    Boolean(activeWorkspace?.two_person_review)
  );
  const [allowSoloOwner, setAllowSoloOwner] = useState(
    Boolean(activeWorkspace?.allow_solo_owner_approval)
  );
  const [retentionDays, setRetentionDays] = useState(
    String(activeWorkspace?.retention_days ?? 365)
  );
  const [useIndiaHolidays, setUseIndiaHolidays] = useState(
    Boolean(activeWorkspace?.use_india_holidays)
  );

  useEffect(() => {
    if (!activeWorkspace) return;
    setWsName(activeWorkspace.name);
    setReviewDays(String(activeWorkspace.review_interval_days));
    setServiceTarget(String(activeWorkspace.service_level_target));
    setTwoPersonReview(activeWorkspace.two_person_review);
    setAllowSoloOwner(activeWorkspace.allow_solo_owner_approval);
    setRetentionDays(String(activeWorkspace.retention_days));
    setUseIndiaHolidays(activeWorkspace.use_india_holidays);
  }, [activeWorkspace]);

  const [settingsMsg, setSettingsMsg] = useState<string | null>(null);
  const [settingsErr, setSettingsErr] = useState<unknown>(null);

  // Invite creator
  const [inviteEmail, setInviteEmail] = useState('');
  const [inviteRole, setInviteRole] = useState<Role>('planner');
  const [inviteCanExport, setInviteCanExport] = useState(true);
  const [inviteHours, setInviteHours] = useState('72');
  const [createdInvite, setCreatedInvite] = useState<CreateInviteResponse | null>(null);
  const [copiedLink, setCopiedLink] = useState(false);

  // New Workspace Modal
  const [newWsOpen, setNewWsOpen] = useState(false);
  const [newWsName, setNewWsName] = useState('');
  const [newWsCurrency, setNewWsCurrency] = useState('INR');
  const [newWsLocCode, setNewWsLocCode] = useState('BLR-WH1');
  const [newWsLocName, setNewWsLocName] = useState('Bengaluru Central');

  // Revoke sessions
  const [revoking, setRevoking] = useState(false);
  const [revokeDone, setRevokeDone] = useState(false);

  const membersQuery = useQuery<MembersResponse, Error>({
    queryKey: ['workspace-members', orgId],
    queryFn: () => apiFetch<MembersResponse>(`/api/v1/workspaces/${orgId}/members`),
    enabled: Boolean(orgId),
  });

  const auditQuery = useQuery<AuditResponse, Error>({
    queryKey: ['workspace-audit', orgId],
    queryFn: () => apiFetch<AuditResponse>('/api/v1/audit'),
    enabled: Boolean(orgId),
  });

  const updateWorkspaceMutation = useMutation({
    mutationFn: () =>
      apiFetch(`/api/v1/workspaces/${orgId}`, {
        method: 'PATCH',
        body: JSON.stringify({
          name: wsName.trim(),
          review_interval_days: Number(reviewDays) || 7,
          service_level_target: Number(serviceTarget) || 0.95,
          two_person_review: twoPersonReview,
          allow_solo_owner_approval: allowSoloOwner,
          retention_days: Number(retentionDays) || 365,
          use_india_holidays: useIndiaHolidays,
        }),
      }),
    onSuccess: async () => {
      setSettingsErr(null);
      setSettingsMsg('Workspace settings saved.');
      toast({ title: 'Workspace policy settings saved', tone: 'teal' });
      await refreshMe();
    },
    onError: (err) => setSettingsErr(err),
  });

  const createWorkspaceMutation = useMutation({
    mutationFn: () =>
      apiFetch<CreateWorkspaceResponse>('/api/v1/workspaces', {
        method: 'POST',
        body: JSON.stringify({
          name: newWsName.trim(),
          currency: newWsCurrency,
          timezone:
            newWsCurrency === 'INR'
              ? 'Asia/Kolkata'
              : newWsCurrency === 'GBP'
                ? 'Europe/London'
                : 'America/New_York',
          review_interval_days: 7,
          default_unit: 'unit',
          first_location_code: newWsLocCode.trim().toUpperCase(),
          first_location_name: newWsLocName.trim(),
        }),
      }),
    onSuccess: async (res) => {
      setNewWsOpen(false);
      setNewWsName('');
      selectWorkspace(res.workspace.id);
      await refreshMe();
    },
    onError: (err) => setSettingsErr(err),
  });

  const updateMemberMutation = useMutation({
    mutationFn: ({
      memberId,
      nextRole,
      nextCanExport,
    }: {
      memberId: string;
      nextRole?: Role;
      nextCanExport?: boolean;
    }) =>
      apiFetch(`/api/v1/workspaces/${orgId}/members/${memberId}`, {
        method: 'PATCH',
        body: JSON.stringify({
          role: nextRole,
          can_export: nextCanExport,
        }),
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['workspace-members', orgId] });
      void refreshMe();
    },
    onError: (err) => setSettingsErr(err),
  });

  const removeMemberMutation = useMutation({
    mutationFn: (memberId: string) =>
      apiFetch(`/api/v1/workspaces/${orgId}/members/${memberId}`, { method: 'DELETE' }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['workspace-members', orgId] });
    },
    onError: (err) => setSettingsErr(err),
  });

  const createInviteMutation = useMutation({
    mutationFn: () =>
      apiFetch<CreateInviteResponse>(`/api/v1/workspaces/${orgId}/invites`, {
        method: 'POST',
        body: JSON.stringify({
          email: inviteEmail.trim(),
          role: inviteRole,
          can_export: inviteCanExport,
          expires_in_hours: Number(inviteHours) || 72,
        }),
      }),
    onSuccess: (res) => {
      setSettingsErr(null);
      setCreatedInvite(res);
      setInviteEmail('');
      setCopiedLink(false);
      void queryClient.invalidateQueries({ queryKey: ['workspace-members', orgId] });
    },
    onError: (err) => setSettingsErr(err),
  });

  const handleRevokeSessions = async () => {
    setRevoking(true);
    setRevokeDone(false);
    setSettingsErr(null);
    try {
      await revokeOtherSessions();
      setRevokeDone(true);
      toast({
        title: 'Other sessions revoked',
        description: 'Prior access tokens invalidated immediately.',
        tone: 'teal',
      });
    } catch (err) {
      setSettingsErr(err);
    } finally {
      setRevoking(false);
    }
  };

  if (!activeWorkspace) {
    return <PageSkeleton rows={4} />;
  }

  const inviteShareUrl = createdInvite
    ? `${window.location.origin}/invite?token=${encodeURIComponent(createdInvite.accept_token)}`
    : '';

  return (
    <div className="space-y-6 pb-16 md:pb-0">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-xl sm:text-2xl font-semibold tracking-tight text-[#102A33]">
            Workspace Settings, Governance &amp; Security
          </h1>
          <p className="mt-1 text-xs sm:text-sm text-[#415B63]">
            Manage replenishment defaults, approval policies, team roles, single-use invites, and
            active sessions.
          </p>
        </div>

        <Dialog open={newWsOpen} onOpenChange={setNewWsOpen}>
          <DialogTrigger asChild>
            <Button variant="outline" size="sm">
              <Plus className="h-4 w-4" />
              New workspace
            </Button>
          </DialogTrigger>
          <DialogContent title="Create additional workspace">
            <form
              onSubmit={(e) => {
                e.preventDefault();
                createWorkspaceMutation.mutate();
              }}
              className="space-y-3.5"
            >
              <div>
                <Label htmlFor="nw-name">Business name</Label>
                <Input
                  id="nw-name"
                  required
                  value={newWsName}
                  onChange={(e) => setNewWsName(e.target.value)}
                />
              </div>
              <div>
                <Label>Currency</Label>
                <Select
                  ariaLabel="New workspace currency"
                  value={newWsCurrency}
                  onValueChange={setNewWsCurrency}
                  options={[
                    { value: 'INR', label: 'INR (₹)' },
                    { value: 'GBP', label: 'GBP (£)' },
                    { value: 'USD', label: 'USD ($)' },
                  ]}
                  className="w-full"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <Label htmlFor="nw-code">Location code</Label>
                  <Input
                    id="nw-code"
                    required
                    value={newWsLocCode}
                    onChange={(e) => setNewWsLocCode(e.target.value)}
                  />
                </div>
                <div>
                  <Label htmlFor="nw-loc">Location name</Label>
                  <Input
                    id="nw-loc"
                    required
                    value={newWsLocName}
                    onChange={(e) => setNewWsLocName(e.target.value)}
                  />
                </div>
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <Button variant="outline" onClick={() => setNewWsOpen(false)}>
                  Cancel
                </Button>
                <Button type="submit" loading={createWorkspaceMutation.isPending}>
                  Create workspace
                </Button>
              </div>
            </form>
          </DialogContent>
        </Dialog>
      </div>

      {Boolean(settingsErr) && <ErrorBanner error={settingsErr} title="Settings error" />}
      {settingsMsg && (
        <div className="rounded-xl border border-[#B2DDD6] bg-[#E6F4F2] p-3 text-xs text-[#00554B]">
          {settingsMsg}
        </div>
      )}

      {/* Account & Session Security + Workspace Switcher */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <Card>
          <CardHeader
            title="Account & Session Security"
            description="Manage your active authentication token and revoke other signed-in devices."
            actions={<KeyRound className="h-4 w-4 text-[#415B63]" />}
          />
          <div className="p-4 sm:p-5 space-y-4 text-xs">
            <div className="grid grid-cols-2 gap-3">
              <div>
                <span className="text-[#415B63] block">Signed in user</span>
                <strong className="text-sm text-[#102A33]">{me?.user.email}</strong>
              </div>
              <div>
                <span className="text-[#415B63] block">Workspace permissions</span>
                <div className="flex items-center gap-1.5 mt-1">
                  <RoleBadge role={role} />
                  <Badge tone={canExport ? 'teal' : 'amber'}>
                    {canExport ? 'Export allowed' : 'Export denied'}
                  </Badge>
                </div>
              </div>
            </div>

            <div className="pt-2 border-t border-[#EDF3F1] flex flex-wrap items-center justify-between gap-3">
              <p className="text-[#415B63] max-w-sm">
                Revoking other sessions immediately invalidates older JWTs on the backend and logs
                out other browsers.
              </p>
              <Button
                variant="outline"
                size="sm"
                loading={revoking}
                onClick={() => void handleRevokeSessions()}
              >
                <ShieldCheck className="h-4 w-4 text-[#006C60]" />
                Revoke other sessions
              </Button>
            </div>
            {revokeDone && (
              <div className="text-[#00554B] font-medium">
                Prior sessions invalidated (`auth_revoked_after` updated).
              </div>
            )}
          </div>
        </Card>

        <Card>
          <CardHeader
            title="Workspace Switcher"
            description="Switch active tenant workspace without cross-tenant mixing."
          />
          <div className="p-4 sm:p-5 space-y-3">
            {workspaces.map((ws) => {
              const active = ws.id === activeWorkspace.id;
              return (
                <div
                  key={ws.id}
                  className={`rounded-lg border p-3 flex items-center justify-between gap-3 ${
                    active ? 'border-[#006C60] bg-[#E6F4F2]/40' : 'border-[#D5E0DD]'
                  }`}
                >
                  <div>
                    <div className="text-sm font-semibold text-[#102A33]">{ws.name}</div>
                    <div className="flex items-center gap-1.5 mt-1">
                      <RoleBadge role={ws.role} />
                      <Badge tone="neutral">{ws.can_export ? 'Can export' : 'No export'}</Badge>
                    </div>
                  </div>
                  {active ? (
                    <Badge tone="teal">Active</Badge>
                  ) : (
                    <Button size="sm" variant="outline" onClick={() => selectWorkspace(ws.id)}>
                      Switch
                    </Button>
                  )}
                </div>
              );
            })}
          </div>
        </Card>
      </div>

      {/* Workspace Policy & Replenishment Settings */}
      <Card>
        <CardHeader
          title="Replenishment, Approval & Retention Policy"
          description={`Currency: ${activeWorkspace.currency} · Timezone: ${activeWorkspace.timezone}`}
          actions={!isOwner ? <Badge tone="neutral">Owner only (read-only)</Badge> : undefined}
        />
        <form
          onSubmit={(e) => {
            e.preventDefault();
            updateWorkspaceMutation.mutate();
          }}
          className="p-4 sm:p-5 space-y-4"
        >
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <div>
              <Label htmlFor="st-name">Workspace name</Label>
              <Input
                id="st-name"
                disabled={!isOwner}
                value={wsName}
                onChange={(e) => setWsName(e.target.value)}
              />
            </div>
            <div>
              <Label htmlFor="st-rev">Default review interval (days)</Label>
              <Input
                id="st-rev"
                type="number"
                min={1}
                disabled={!isOwner}
                value={reviewDays}
                onChange={(e) => setReviewDays(e.target.value)}
              />
            </div>
            <div>
              <Label>Service level target</Label>
              <Select
                ariaLabel="Service level target"
                disabled={!isOwner}
                value={serviceTarget}
                onValueChange={setServiceTarget}
                options={[
                  { value: '0.9', label: '90%' },
                  { value: '0.95', label: '95%' },
                  { value: '0.98', label: '98%' },
                  { value: '0.99', label: '99%' },
                ]}
                className="w-full"
              />
            </div>
            <div>
              <Label htmlFor="st-ret">Audit &amp; snapshot retention (days)</Label>
              <Input
                id="st-ret"
                type="number"
                min={30}
                disabled={!isOwner}
                value={retentionDays}
                onChange={(e) => setRetentionDays(e.target.value)}
              />
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-4 pt-1 text-xs">
            <label className="flex items-start gap-2.5 rounded-lg border border-[#D5E0DD] p-3 cursor-pointer">
              <input
                type="checkbox"
                disabled={!isOwner}
                checked={twoPersonReview}
                onChange={(e) => setTwoPersonReview(e.target.checked)}
                className="mt-0.5"
              />
              <div>
                <div className="font-semibold text-[#102A33]">Enforce two-person review</div>
                <p className="text-[#415B63] mt-0.5">
                  The user who submitted a plan version cannot approve it.
                </p>
              </div>
            </label>

            <label className="flex items-start gap-2.5 rounded-lg border border-[#D5E0DD] p-3 cursor-pointer">
              <input
                type="checkbox"
                disabled={!isOwner}
                checked={allowSoloOwner}
                onChange={(e) => setAllowSoloOwner(e.target.checked)}
                className="mt-0.5"
              />
              <div>
                <div className="font-semibold text-[#102A33]">Allow solo-owner approval</div>
                <p className="text-[#415B63] mt-0.5">
                  When two-person review is off, solo owners may approve their own draft.
                </p>
              </div>
            </label>

            <label className="flex items-start gap-2.5 rounded-lg border border-[#D5E0DD] p-3 cursor-pointer">
              <input
                type="checkbox"
                disabled={!isOwner}
                checked={useIndiaHolidays}
                onChange={(e) => setUseIndiaHolidays(e.target.checked)}
                className="mt-0.5"
              />
              <div>
                <div className="font-semibold text-[#102A33]">India holiday calendar</div>
                <p className="text-[#415B63] mt-0.5">
                  Use national/gazetted calendar awareness (`country_holidays("IN")`).
                </p>
              </div>
            </label>
          </div>

          {isOwner && (
            <>
              <div className="hidden md:flex justify-end">
                <Button type="submit" loading={updateWorkspaceMutation.isPending}>
                  Save policy settings
                </Button>
              </div>
              <div className="md:hidden fixed bottom-0 inset-x-0 z-20 border-t border-[#D5E0DD] bg-white/95 backdrop-blur-xs px-4 py-2.5 flex items-center justify-between gap-2 shadow-[0_-2px_8px_rgba(16,42,51,0.06)]">
                <span className="text-xs text-[#415B63] truncate">Workspace policy</span>
                <Button type="submit" size="sm" loading={updateWorkspaceMutation.isPending}>
                  Save policy settings
                </Button>
              </div>
            </>
          )}
        </form>
      </Card>

      {/* Team Members & Single-Use Invite Creator */}
      <Card>
        <CardHeader
          title="Members & Single-Use Invitations"
          description="Control roles (Owner, Planner, Approver, Viewer) and CSV/XLSX/PDF export access."
        />
        <div className="p-4 sm:p-5 space-y-5">
          {isOwner && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                createInviteMutation.mutate();
              }}
              className="rounded-xl border border-[#D5E0DD] bg-[#FAFDFC] p-4 space-y-3"
            >
              <div className="text-xs font-semibold text-[#102A33] flex items-center gap-1.5">
                <UserPlus className="h-4 w-4 text-[#006C60]" />
                Create single-use expiring invite
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3 items-end">
                <div className="lg:col-span-2">
                  <Label htmlFor="inv-email">Teammate email</Label>
                  <Input
                    id="inv-email"
                    type="email"
                    required
                    placeholder="planner@company.com"
                    value={inviteEmail}
                    onChange={(e) => setInviteEmail(e.target.value)}
                  />
                </div>
                <div>
                  <Label>Role</Label>
                  <Select
                    ariaLabel="Invited role"
                    value={inviteRole}
                    onValueChange={(v) => setInviteRole(v as Role)}
                    options={[
                      { value: 'planner', label: 'Planner' },
                      { value: 'approver', label: 'Approver' },
                      { value: 'viewer', label: 'Viewer' },
                      { value: 'owner', label: 'Owner' },
                    ]}
                    className="w-full"
                  />
                </div>
                <div>
                  <Label htmlFor="inv-hrs">Expires (hours)</Label>
                  <Input
                    id="inv-hrs"
                    type="number"
                    min={1}
                    max={720}
                    value={inviteHours}
                    onChange={(e) => setInviteHours(e.target.value)}
                  />
                </div>
                <div className="flex items-center justify-between gap-2">
                  <label className="inline-flex items-center gap-1.5 text-xs text-[#25434D] cursor-pointer">
                    <input
                      type="checkbox"
                      checked={inviteCanExport}
                      onChange={(e) => setInviteCanExport(e.target.checked)}
                    />
                    Can export
                  </label>
                  <Button type="submit" size="sm" loading={createInviteMutation.isPending}>
                    Generate link
                  </Button>
                </div>
              </div>

              {createdInvite && (
                <div className="rounded-lg border border-[#B2DDD6] bg-[#E6F4F2] p-3 text-xs space-y-1.5">
                  <div className="font-semibold text-[#00554B]">
                    One-time invite link generated (expires {formatDateTime(createdInvite.expires_at)})
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <code className="flex-1 truncate rounded bg-white px-2 py-1 border border-[#D5E0DD] text-[11px] text-[#102A33]">
                      {inviteShareUrl}
                    </code>
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      onClick={() => {
                        void navigator.clipboard.writeText(inviteShareUrl);
                        setCopiedLink(true);
                        toast({
                          title: 'Invite link copied',
                          description: 'Share this single-use token URL with your teammate.',
                          tone: 'blue',
                        });
                      }}
                    >
                      {copiedLink ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                      {copiedLink ? 'Copied' : 'Copy'}
                    </Button>
                  </div>
                </div>
              )}
            </form>
          )}

          {membersQuery.isError ? (
            <ErrorBanner error={membersQuery.error} />
          ) : (
            <div className="overflow-x-auto rounded-lg border border-[#D5E0DD]">
              <table className="w-full text-left text-xs border-collapse">
                <thead className="bg-[#EDF3F1] text-[#25434D]">
                  <tr>
                    <th className="px-3 py-2 font-semibold">Member</th>
                    <th className="px-3 py-2 font-semibold">Role</th>
                    <th className="px-3 py-2 font-semibold">Export Access</th>
                    <th className="px-3 py-2 font-semibold">Joined</th>
                    {isOwner && <th className="px-3 py-2 font-semibold text-right">Actions</th>}
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#EDF3F1]">
                  {(membersQuery.data?.members ?? []).map((m) => (
                    <tr key={m.id}>
                      <td className="px-3 py-2.5">
                        <div className="font-semibold text-[#102A33]">
                          {m.full_name || m.email}
                        </div>
                        <div className="text-[#415B63]">{m.email}</div>
                      </td>
                      <td className="px-3 py-2.5">
                        {isOwner && m.user_id !== me?.user.id ? (
                          <Select
                            ariaLabel={`Role for ${m.email}`}
                            value={m.role}
                            onValueChange={(nextRole) =>
                              updateMemberMutation.mutate({
                                memberId: m.id,
                                nextRole: nextRole as Role,
                              })
                            }
                            options={[
                              { value: 'owner', label: 'owner' },
                              { value: 'planner', label: 'planner' },
                              { value: 'approver', label: 'approver' },
                              { value: 'viewer', label: 'viewer' },
                            ]}
                          />
                        ) : (
                          <RoleBadge role={m.role} />
                        )}
                      </td>
                      <td className="px-3 py-2.5">
                        <label className="inline-flex items-center gap-1.5 cursor-pointer">
                          <input
                            type="checkbox"
                            disabled={!isOwner}
                            checked={m.can_export}
                            onChange={(e) =>
                              updateMemberMutation.mutate({
                                memberId: m.id,
                                nextCanExport: e.target.checked,
                              })
                            }
                          />
                          <span>{m.can_export ? 'Allowed' : 'Restricted'}</span>
                        </label>
                      </td>
                      <td className="px-3 py-2.5 text-[#415B63] tabular-nums">
                        {formatDateTime(m.created_at)}
                      </td>
                      {isOwner && (
                        <td className="px-3 py-2.5 text-right">
                          {m.user_id !== me?.user.id && (
                            <Button
                              variant="ghost"
                              size="sm"
                              onClick={() => removeMemberMutation.mutate(m.id)}
                            >
                              <Trash2 className="h-3.5 w-3.5 text-[#B32635]" />
                            </Button>
                          )}
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {(membersQuery.data?.invitations.length ?? 0) > 0 && (
            <div className="space-y-2">
              <div className="text-xs font-semibold text-[#102A33]">Pending / Recent Invitations</div>
              <div className="divide-y divide-[#EDF3F1] rounded-lg border border-[#D5E0DD]">
                {membersQuery.data!.invitations.map((inv) => (
                  <div
                    key={inv.id}
                    className="px-3 py-2 flex flex-wrap items-center justify-between gap-2 text-xs"
                  >
                    <div>
                      <span className="font-medium text-[#102A33]">{inv.email}</span> ·{' '}
                      <span className="capitalize">{inv.role}</span>
                    </div>
                    <div className="text-[#415B63] tabular-nums">
                      {inv.accepted_at ? (
                        <Badge tone="teal">Accepted</Badge>
                      ) : (
                        `Expires ${formatDateTime(inv.expires_at)}`
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </Card>

      {/* Audit Log Viewer */}
      <Card>
        <CardHeader
          title="Workspace Audit Log"
          description="Immutable log of workspace changes, plan approvals, imports, and policy decisions"
        />
        <div className="overflow-x-auto max-h-96">
          {auditQuery.isError ? (
            <div className="p-4">
              <ErrorBanner error={auditQuery.error} />
            </div>
          ) : (
            <table className="w-full text-left text-xs border-collapse tabular-nums">
              <thead className="sticky top-0 bg-[#EDF3F1] text-[#25434D]">
                <tr>
                  <th className="px-4 py-2 font-semibold">Timestamp</th>
                  <th className="px-3 py-2 font-semibold">Actor</th>
                  <th className="px-3 py-2 font-semibold">Action</th>
                  <th className="px-3 py-2 font-semibold">Resource</th>
                  <th className="px-4 py-2 font-semibold">Policy / Details</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#EDF3F1]">
                {(auditQuery.data?.events ?? []).length === 0 ? (
                  <tr>
                    <td colSpan={5} className="px-4 py-4 text-[#415B63]">
                      No audit events recorded yet.
                    </td>
                  </tr>
                ) : (
                  auditQuery.data!.events.map((ev) => (
                    <tr key={ev.id} className="hover:bg-[#F5F8F7]">
                      <td className="px-4 py-2 whitespace-nowrap text-[#415B63]">
                        {formatDateTime(ev.created_at)}
                      </td>
                      <td className="px-3 py-2 text-[#102A33]">{ev.actor_email || 'system'}</td>
                      <td className="px-3 py-2 font-mono text-[#006C60]">{ev.action}</td>
                      <td className="px-3 py-2 text-[#25434D]">
                        {ev.resource_type}
                        {ev.resource_id ? ` (${ev.resource_id.slice(0, 8)})` : ''}
                      </td>
                      <td className="px-4 py-2 text-[#415B63]">
                        {ev.policy_rule ? `[${ev.policy_rule}] ` : ''}
                        {Object.keys(ev.details ?? {}).length > 0
                          ? JSON.stringify(ev.details)
                          : '—'}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          )}
        </div>
      </Card>
    </div>
  );
}
