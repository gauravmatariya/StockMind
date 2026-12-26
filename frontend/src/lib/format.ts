import { clsx, type ClassValue } from 'clsx';
import { twMerge } from 'tailwind-merge';

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

const CURRENCY_LOCALE_MAP: Record<string, string> = {
  INR: 'en-IN',
  GBP: 'en-GB',
  USD: 'en-US',
};

export function getCurrencyLocale(currency: string): string {
  return CURRENCY_LOCALE_MAP[currency.toUpperCase()] ?? 'en-US';
}

export function formatMoneyMinor(
  minor: number | null | undefined,
  currency: string = 'INR',
  options?: { nullLabel?: string; forceDecimals?: boolean }
): string {
  if (minor === null || minor === undefined || Number.isNaN(minor)) {
    return options?.nullLabel ?? 'Cost missing';
  }
  const major = minor / 100;
  const hasFraction = minor % 100 !== 0;
  const locale = getCurrencyLocale(currency);
  try {
    return new Intl.NumberFormat(locale, {
      style: 'currency',
      currency: currency.toUpperCase(),
      minimumFractionDigits: options?.forceDecimals || hasFraction ? 2 : 0,
      maximumFractionDigits: 2,
    }).format(major);
  } catch {
    return `${currency} ${major.toFixed(2)}`;
  }
}

export function parseMajorToMinor(input: string | number): number | null {
  const cleaned = String(input).replace(/[,\s₹£$]/g, '').trim();
  if (!cleaned) return null;
  const parsed = Number(cleaned);
  if (!Number.isFinite(parsed) || parsed < 0) return null;
  return Math.round(parsed * 100);
}

export function formatQty(
  qty: string | number | null | undefined,
  unit?: string,
  currencyForLocale: string = 'INR'
): string {
  if (qty === null || qty === undefined || qty === '') return '—';
  const numeric = typeof qty === 'number' ? qty : Number(qty);
  if (!Number.isFinite(numeric)) return String(qty);
  const locale = getCurrencyLocale(currencyForLocale);
  const formatted = new Intl.NumberFormat(locale, {
    minimumFractionDigits: 0,
    maximumFractionDigits: 4,
  }).format(numeric);
  return unit ? `${formatted} ${unit}` : formatted;
}

export function formatNumber(
  value: number | null | undefined,
  decimals: number = 1,
  currencyForLocale: string = 'INR'
): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—';
  return new Intl.NumberFormat(getCurrencyLocale(currencyForLocale), {
    minimumFractionDigits: 0,
    maximumFractionDigits: decimals,
  }).format(value);
}

export function formatWape(wape: number | null | undefined): string {
  if (wape === null || wape === undefined || !Number.isFinite(wape)) {
    return 'Unavailable';
  }
  return `${(wape * 100).toFixed(1)}%`;
}

export function formatPercent(ratio: number | null | undefined, decimals: number = 1): string {
  if (ratio === null || ratio === undefined || !Number.isFinite(ratio)) return '—';
  return `${(ratio * 100).toFixed(decimals)}%`;
}

export function formatDate(isoOrDate: string | null | undefined): string {
  if (!isoOrDate) return '—';
  // Keep calendar YYYY-MM-DD intact without UTC shift
  if (/^\d{4}-\d{2}-\d{2}$/.test(isoOrDate)) {
    const [y, m, d] = isoOrDate.split('-').map(Number);
    if (y && m && d) {
      const dt = new Date(Date.UTC(y, m - 1, d));
      return new Intl.DateTimeFormat('en-IN', {
        day: '2-digit',
        month: 'short',
        year: 'numeric',
        timeZone: 'UTC',
      }).format(dt);
    }
  }
  const dt = new Date(isoOrDate);
  if (Number.isNaN(dt.getTime())) return isoOrDate;
  return new Intl.DateTimeFormat('en-IN', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
  }).format(dt);
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return iso;
  return new Intl.DateTimeFormat('en-IN', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  }).format(dt);
}
