import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Bell, Check, CheckCircle2, RefreshCw } from 'lucide-react';
import { apiFetch } from '../lib/api';
import { formatDateTime } from '../lib/format';
import type { AlertsResponse } from '../types/api';
import { Badge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { Card } from '../components/ui/Card';
import { EmptyState, ErrorBanner } from '../components/ui/DataState';
import { Select } from '../components/ui/Select';
import { PageSkeleton } from '../components/ui/Skeleton';
import { useToast } from '../components/ui/Toast';

export function AlertsPage() {
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const [typeFilter, setTypeFilter] = useState('');
  const [ackFilter, setAckFilter] = useState('unacknowledged');
  const [ackError, setAckError] = useState<unknown>(null);

  const alertsQuery = useQuery<AlertsResponse, Error>({
    queryKey: ['alerts'],
    queryFn: () => apiFetch<AlertsResponse>('/api/v1/alerts'),
    placeholderData: keepPreviousData,
  });

  const ackMutation = useMutation({
    mutationFn: (alertId: string) =>
      apiFetch(`/api/v1/alerts/${alertId}/ack`, { method: 'POST' }),
    onSuccess: () => {
      setAckError(null);
      toast({
        title: 'Alert acknowledged',
        tone: 'teal',
      });
      void queryClient.invalidateQueries({ queryKey: ['alerts'] });
    },
    onError: (err) => setAckError(err),
  });

  const filteredAlerts = useMemo(() => {
    const list = alertsQuery.data?.alerts ?? [];
    return list.filter((a) => {
      if (typeFilter && a.alert_type !== typeFilter) return false;
      if (ackFilter === 'unacknowledged' && a.acknowledged_at) return false;
      if (ackFilter === 'acknowledged' && !a.acknowledged_at) return false;
      return true;
    });
  }, [alertsQuery.data?.alerts, typeFilter, ackFilter]);

  if (alertsQuery.isLoading) {
    return <PageSkeleton rows={5} />;
  }

  if (alertsQuery.isError) {
    return (
      <div className="space-y-4">
        <h1 className="text-xl font-semibold text-[#102A33]">Operational Alerts</h1>
        <ErrorBanner error={alertsQuery.error} onRetry={() => alertsQuery.refetch()} />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-xl sm:text-2xl font-semibold tracking-tight text-[#102A33]">
            Operational Alerts
          </h1>
          <p className="mt-1 text-xs sm:text-sm text-[#415B63]">
            Stockout risk warnings, supplier inbound delays, stale snapshots, and unusual demand
            spikes.
          </p>
        </div>

        <Button
          variant="outline"
          size="sm"
          onClick={() => alertsQuery.refetch()}
          loading={alertsQuery.isFetching}
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Refresh
        </Button>
      </div>

      {Boolean(ackError) && <ErrorBanner error={ackError} title="Could not acknowledge alert" />}

      <Card className="p-4 flex flex-wrap gap-3 items-center">
        <Select
          ariaLabel="Filter alert type"
          value={typeFilter}
          onValueChange={setTypeFilter}
          options={[
            { value: '', label: 'All alert types' },
            { value: 'stockout_risk', label: 'Stockout risk' },
            { value: 'inbound_delay', label: 'Inbound delay' },
            { value: 'stale_feed', label: 'Stale feed / snapshot' },
            { value: 'unusual_demand', label: 'Unusual demand' },
          ]}
        />
        <Select
          ariaLabel="Filter acknowledgment state"
          value={ackFilter}
          onValueChange={setAckFilter}
          options={[
            { value: 'unacknowledged', label: 'Unacknowledged' },
            { value: 'acknowledged', label: 'Acknowledged' },
            { value: 'all', label: 'All alerts' },
          ]}
        />
      </Card>

      {filteredAlerts.length === 0 ? (
        <EmptyState
          title="No alerts in this view"
          description="Operational exceptions such as early stockout risk, delayed POs, or stale inventory snapshots will appear here."
          icon={<Bell className="h-5 w-5" />}
        />
      ) : (
        <div className="space-y-3">
          {filteredAlerts.map((alert) => (
            <Card key={alert.id} className="p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
              <div className="space-y-1.5 min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge
                    tone={
                      alert.severity === 'critical'
                        ? 'red'
                        : alert.severity === 'warning'
                          ? 'amber'
                          : 'blue'
                    }
                  >
                    {alert.severity}
                  </Badge>
                  <Badge tone="neutral">{alert.alert_type.replace('_', ' ')}</Badge>
                  <span className="text-sm font-semibold text-[#102A33]">{alert.title}</span>
                </div>
                <p className="text-xs text-[#25434D]">{alert.message}</p>
                <div className="flex flex-wrap items-center gap-3 text-[11px] text-[#415B63] tabular-nums">
                  <span>{formatDateTime(alert.created_at)}</span>
                  {alert.sku && (
                    <Link
                      to={`/inventory/${encodeURIComponent(alert.sku)}${
                        alert.location_code
                          ? `?location_code=${encodeURIComponent(alert.location_code)}`
                          : ''
                      }`}
                      className="text-[#006C60] font-medium hover:underline"
                    >
                      Inspect {alert.sku} →
                    </Link>
                  )}
                </div>
              </div>

              <div className="shrink-0">
                {alert.acknowledged_at ? (
                  <span className="inline-flex items-center gap-1 text-xs font-medium text-[#006C60]">
                    <CheckCircle2 className="h-4 w-4" />
                    Acknowledged
                  </span>
                ) : (
                  <Button
                    size="sm"
                    variant="outline"
                    loading={ackMutation.isPending && ackMutation.variables === alert.id}
                    onClick={() => ackMutation.mutate(alert.id)}
                  >
                    <Check className="h-3.5 w-3.5" />
                    Acknowledge
                  </Button>
                )}
              </div>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
