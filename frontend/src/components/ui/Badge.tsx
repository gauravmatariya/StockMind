import React from 'react';
import { cn } from '../../lib/format';
import type { ConfidenceLevel, PlanStatus, RecommendationStatus, Role } from '../../types/api';

type BadgeTone = 'neutral' | 'teal' | 'blue' | 'amber' | 'red' | 'ink';

const TONE_CLASSES: Record<BadgeTone, string> = {
  neutral: 'bg-[#EDF3F1] text-[#25434D] border-[#D5E0DD]',
  teal: 'bg-[#E6F4F2] text-[#00554B] border-[#B2DDD6]',
  blue: 'bg-[#EBF0FA] text-[#24479E] border-[#C5D5F5]',
  amber: 'bg-[#FDF3E3] text-[#875000] border-[#F0D3A0]',
  red: 'bg-[#FCECEF] text-[#B32635] border-[#F1BCC2]',
  ink: 'bg-[#102A33] text-white border-[#102A33]',
};

export function Badge({
  children,
  tone = 'neutral',
  className,
}: {
  children: React.ReactNode;
  tone?: BadgeTone;
  className?: string;
}) {
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-xs font-medium whitespace-nowrap',
        TONE_CLASSES[tone],
        className
      )}
    >
      {children}
    </span>
  );
}

export function StatusFlagBadge({ status }: { status: RecommendationStatus | string }) {
  switch (status) {
    case 'expedite_or_transfer':
      return <Badge tone="red">Expedite / Transfer</Badge>;
    case 'blocked_missing_cost':
      return <Badge tone="red">Missing Cost</Badge>;
    case 'infeasible':
      return <Badge tone="red">Infeasible</Badge>;
    case 'deferred':
      return <Badge tone="amber">Deferred (Budget)</Badge>;
    case 'zero_need':
      return <Badge tone="neutral">Covered</Badge>;
    case 'ok':
      return <Badge tone="teal">Funded / OK</Badge>;
    default:
      return <Badge tone="neutral">{status}</Badge>;
  }
}

export function PlanStatusBadge({ status }: { status: PlanStatus | string }) {
  switch (status) {
    case 'approved':
      return <Badge tone="teal">Approved</Badge>;
    case 'in_review':
      return <Badge tone="blue">In Review</Badge>;
    case 'rejected':
      return <Badge tone="red">Rejected</Badge>;
    case 'stale':
      return <Badge tone="amber">Stale — Re-approval Needed</Badge>;
    case 'draft':
    default:
      return <Badge tone="neutral">Draft</Badge>;
  }
}

export function ConfidenceBadge({ level }: { level: ConfidenceLevel | string }) {
  switch (level) {
    case 'standard':
      return <Badge tone="teal">Standard confidence</Badge>;
    case 'low':
      return <Badge tone="amber">Low confidence</Badge>;
    case 'insufficient':
      return <Badge tone="red">Insufficient history</Badge>;
    case 'manual':
      return <Badge tone="blue">Manual override</Badge>;
    default:
      return <Badge tone="neutral">{level}</Badge>;
  }
}

export function RoleBadge({ role }: { role: Role | string | null }) {
  if (!role) return null;
  const tones: Record<string, BadgeTone> = {
    owner: 'ink',
    planner: 'teal',
    approver: 'blue',
    viewer: 'neutral',
  };
  return <Badge tone={tones[role] ?? 'neutral'} className="capitalize">{role}</Badge>;
}
