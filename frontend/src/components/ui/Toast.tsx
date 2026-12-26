import React, { createContext, useCallback, useContext, useState } from 'react';
import { AlertCircle, CheckCircle2, Info, X } from 'lucide-react';
import { cn } from '../../lib/format';

export type ToastTone = 'teal' | 'blue' | 'amber' | 'red';

export interface ToastInput {
  title: string;
  description?: string;
  tone?: ToastTone;
  durationMs?: number;
}

interface ToastItem extends ToastInput {
  id: string;
}

interface ToastContextValue {
  toast: (input: ToastInput) => void;
  dismiss: (id: string) => void;
}

const ToastContext = createContext<ToastContextValue | null>(null);

const TONE_STYLES: Record<ToastTone, string> = {
  teal: 'border-[#B2DDD6] bg-white text-[#102A33]',
  blue: 'border-[#C5D5F5] bg-white text-[#102A33]',
  amber: 'border-[#F0D3A0] bg-[#FDF3E3] text-[#875000]',
  red: 'border-[#F1BCC2] bg-[#FCECEF] text-[#B32635]',
};

const ICON_STYLES: Record<ToastTone, string> = {
  teal: 'text-[#006C60]',
  blue: 'text-[#315AC3]',
  amber: 'text-[#875000]',
  red: 'text-[#B32635]',
};

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);

  const dismiss = useCallback((id: string) => {
    setItems((prev) => prev.filter((item) => item.id !== id));
  }, []);

  const toast = useCallback(
    ({ title, description, tone = 'teal', durationMs = 3500 }: ToastInput) => {
      const id = `toast_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`;
      setItems((prev) => [...prev.slice(-3), { id, title, description, tone, durationMs }]);
      window.setTimeout(() => {
        setItems((prev) => prev.filter((item) => item.id !== id));
      }, durationMs);
    },
    []
  );

  return (
    <ToastContext.Provider value={{ toast, dismiss }}>
      {children}
      <div
        aria-live="polite"
        aria-atomic="false"
        className="pointer-events-none fixed bottom-20 md:bottom-5 right-4 z-50 flex flex-col gap-2 w-[min(22rem,calc(100vw-2rem))]"
      >
        {items.map((item) => {
          const tone = item.tone ?? 'teal';
          return (
            <div
              key={item.id}
              role="status"
              className={cn(
                'pointer-events-auto rounded-xl border p-3.5 shadow-lg flex items-start gap-2.5 animate-sm-toast-in',
                TONE_STYLES[tone]
              )}
            >
              {tone === 'red' || tone === 'amber' ? (
                <AlertCircle className={cn('h-4 w-4 shrink-0 mt-0.5', ICON_STYLES[tone])} />
              ) : tone === 'blue' ? (
                <Info className={cn('h-4 w-4 shrink-0 mt-0.5', ICON_STYLES[tone])} />
              ) : (
                <CheckCircle2 className={cn('h-4 w-4 shrink-0 mt-0.5', ICON_STYLES[tone])} />
              )}
              <div className="min-w-0 flex-1 text-xs">
                <div className="font-semibold leading-snug">{item.title}</div>
                {item.description && (
                  <p className="mt-0.5 text-[#415B63] leading-snug">{item.description}</p>
                )}
              </div>
              <button
                type="button"
                aria-label="Dismiss notification"
                onClick={() => dismiss(item.id)}
                className="rounded p-0.5 text-[#415B63] hover:bg-[#EDF3F1] hover:text-[#102A33] cursor-pointer"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          );
        })}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast(): ToastContextValue {
  const ctx = useContext(ToastContext);
  if (!ctx) {
    throw new Error('useToast must be used inside ToastProvider');
  }
  return ctx;
}
