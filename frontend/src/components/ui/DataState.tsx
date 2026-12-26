import React from 'react';
import { AlertCircle, RefreshCw, ShieldAlert, Inbox } from 'lucide-react';
import { ApiClientError } from '../../lib/api';
import { Button } from './Button';
import { Card } from './Card';

export function ErrorBanner({
  error,
  onRetry,
  title,
}: {
  error: unknown;
  onRetry?: () => void;
  title?: string;
}) {
  const apiErr = error instanceof ApiClientError ? error : null;
  const isForbidden = apiErr?.status === 403;
  const isConflict = apiErr?.status === 409;
  const isRateLimit = apiErr?.status === 429;

  const message =
    apiErr?.message ||
    (error instanceof Error ? error.message : 'Unable to reach StockMind API.');

  const toneStyles = isConflict
    ? 'bg-[#FDF3E3] border-[#F0D3A0] text-[#875000]'
    : 'bg-[#FCECEF] border-[#F1BCC2] text-[#B32635]';

  return (
    <div
      role="alert"
      className={`rounded-xl border p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3 ${toneStyles}`}
    >
      <div className="flex items-start gap-3">
        {isForbidden ? (
          <ShieldAlert className="h-5 w-5 shrink-0 mt-0.5" aria-hidden="true" />
        ) : (
          <AlertCircle className="h-5 w-5 shrink-0 mt-0.5" aria-hidden="true" />
        )}
        <div className="space-y-1 text-sm">
          <div className="font-semibold">
            {title ||
              (isForbidden
                ? 'Permission required'
                : isConflict
                  ? 'Plan updated elsewhere (409 conflict)'
                  : isRateLimit
                    ? 'Rate limit reached'
                    : 'Unable to load data')}
          </div>
          <p className="text-xs leading-relaxed text-[#102A33]">{message}</p>
          {apiErr?.code && (
            <div className="text-[11px] font-mono text-[#415B63]">
              Code: {apiErr.code}
              {apiErr.requestId ? ` · Request ID: ${apiErr.requestId}` : ''}
              {apiErr.retryAfterSeconds ? ` · Retry after ${apiErr.retryAfterSeconds}s` : ''}
            </div>
          )}
        </div>
      </div>
      {onRetry && (
        <Button variant="outline" size="sm" onClick={onRetry} className="shrink-0">
          <RefreshCw className="h-3.5 w-3.5" />
          Retry
        </Button>
      )}
    </div>
  );
}

export function EmptyState({
  title,
  description,
  action,
  icon,
}: {
  title: string;
  description: string;
  action?: React.ReactNode;
  icon?: React.ReactNode;
}) {
  return (
    <Card className="p-8 text-center">
      <div className="mx-auto mb-3 flex h-11 w-11 items-center justify-center rounded-full bg-[#EDF3F1] text-[#006C60]">
        {icon ?? <Inbox className="h-5 w-5" aria-hidden="true" />}
      </div>
      <h3 className="text-base font-semibold text-[#102A33]">{title}</h3>
      <p className="mx-auto mt-1.5 max-w-md text-sm text-[#415B63]">{description}</p>
      {action && <div className="mt-5 flex flex-wrap justify-center gap-2.5">{action}</div>}
    </Card>
  );
}
