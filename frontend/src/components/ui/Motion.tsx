import React, { useEffect, useRef, useState } from 'react';
import { cn } from '../../lib/format';

export function PageTransition({
  children,
  className,
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return <div className={cn('animate-sm-fade-up', className)}>{children}</div>;
}

export function StaggerItem({
  index = 0,
  children,
  className,
}: {
  index?: number;
  children: React.ReactNode;
  className?: string;
}) {
  const delayMs = Math.min(Math.max(index, 0) * 45, 240);
  return (
    <div
      className={cn('animate-sm-fade-up', className)}
      style={delayMs > 0 ? { animationDelay: `${delayMs}ms` } : undefined}
    >
      {children}
    </div>
  );
}

export function AnimatedNumber({
  value,
  formatter,
  durationMs = 360,
  className,
}: {
  value: number;
  formatter: (v: number) => string;
  durationMs?: number;
  className?: string;
}) {
  const [display, setDisplay] = useState<number>(value);
  const currentRef = useRef<number>(value);

  useEffect(() => {
    if (!Number.isFinite(value)) {
      setDisplay(value);
      currentRef.current = value;
      return;
    }

    const prefersReduced =
      typeof window !== 'undefined' &&
      typeof window.matchMedia === 'function' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    if (prefersReduced || Math.abs(currentRef.current - value) < 0.001) {
      currentRef.current = value;
      setDisplay(value);
      return;
    }

    const startVal = currentRef.current;
    const delta = value - startVal;
    const startTime = performance.now();
    let frameId = 0;

    const tick = (now: number) => {
      const elapsed = now - startTime;
      const t = Math.min(1, elapsed / durationMs);
      const eased = 1 - Math.pow(1 - t, 3);
      const next = startVal + delta * eased;
      currentRef.current = next;
      setDisplay(next);
      if (t < 1) {
        frameId = window.requestAnimationFrame(tick);
      } else {
        currentRef.current = value;
        setDisplay(value);
      }
    };

    frameId = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(frameId);
  }, [value, durationMs]);

  return <span className={cn('tabular-nums', className)}>{formatter(display)}</span>;
}

const METER_TONES: Record<'teal' | 'blue' | 'amber' | 'red' | 'ink', string> = {
  teal: 'bg-[#006C60]',
  blue: 'bg-[#315AC3]',
  amber: 'bg-[#875000]',
  red: 'bg-[#B32635]',
  ink: 'bg-[#102A33]',
};

export function AnimatedMeter({
  pct,
  tone = 'teal',
  className,
  heightClass = 'h-2',
  ariaLabel,
}: {
  pct: number;
  tone?: 'teal' | 'blue' | 'amber' | 'red' | 'ink';
  className?: string;
  heightClass?: string;
  ariaLabel?: string;
}) {
  const clamped = Math.max(0, Math.min(100, Number.isFinite(pct) ? pct : 0));
  return (
    <div
      role={ariaLabel ? 'progressbar' : undefined}
      aria-label={ariaLabel}
      aria-valuenow={ariaLabel ? Math.round(clamped) : undefined}
      aria-valuemin={ariaLabel ? 0 : undefined}
      aria-valuemax={ariaLabel ? 100 : undefined}
      className={cn('w-full rounded-full bg-[#EDF3F1] overflow-hidden', heightClass, className)}
    >
      <div
        className={cn(
          'h-full rounded-full transition-[width] duration-500 ease-out animate-sm-bar-fill',
          METER_TONES[tone]
        )}
        style={{ width: `${clamped}%` }}
      />
    </div>
  );
}
