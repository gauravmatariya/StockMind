import React from 'react';
import { cn } from '../../lib/format';

export function Card({
  children,
  className,
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        'bg-white border border-[#D5E0DD] rounded-xl shadow-[0_1px_2px_rgba(16,42,51,0.04)] transition-colors duration-200 hover:border-[#BACBC6]',
        className
      )}
    >
      {children}
    </div>
  );
}

export function CardHeader({
  title,
  description,
  actions,
  className,
}: {
  title: React.ReactNode;
  description?: React.ReactNode;
  actions?: React.ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        'px-4 py-3.5 sm:px-5 border-b border-[#EDF3F1] flex flex-wrap items-start justify-between gap-3',
        className
      )}
    >
      <div className="min-w-0">
        <h2 className="text-[15px] font-semibold text-[#102A33] leading-snug">{title}</h2>
        {description && <p className="text-xs text-[#415B63] mt-0.5">{description}</p>}
      </div>
      {actions && (
        <div className="flex flex-wrap items-center gap-2 max-w-full min-w-0">{actions}</div>
      )}
    </div>
  );
}

export function KpiCard({
  label,
  value,
  subtext,
  tone = 'default',
  icon,
}: {
  label: string;
  value: React.ReactNode;
  subtext?: React.ReactNode;
  tone?: 'default' | 'teal' | 'blue' | 'amber' | 'red';
  icon?: React.ReactNode;
}) {
  const accentMap = {
    default: 'border-t-[#102A33]',
    teal: 'border-t-[#006C60]',
    blue: 'border-t-[#315AC3]',
    amber: 'border-t-[#875000]',
    red: 'border-t-[#B32635]',
  };
  const iconPillMap = {
    default: 'bg-[#EDF3F1] text-[#102A33]',
    teal: 'bg-[#E6F4F2] text-[#006C60]',
    blue: 'bg-[#EBF0FA] text-[#315AC3]',
    amber: 'bg-[#FDF3E3] text-[#875000]',
    red: 'bg-[#FCECEF] text-[#B32635]',
  };
  return (
    <Card className={cn('p-4 border-t-2', accentMap[tone])}>
      <div className="flex items-start justify-between gap-2">
        <span className="text-xs font-medium text-[#415B63]">{label}</span>
        {icon && (
          <span
            className={cn(
              'inline-flex h-7 w-7 items-center justify-center rounded-lg shrink-0',
              iconPillMap[tone]
            )}
          >
            {icon}
          </span>
        )}
      </div>
      <div className="mt-2 text-xl sm:text-2xl font-semibold tracking-tight text-[#102A33] tabular-nums break-words">
        {value}
      </div>
      {subtext && <div className="mt-1 text-xs text-[#415B63] tabular-nums">{subtext}</div>}
    </Card>
  );
}
