import { cn } from '../lib/format';

interface BrandMarkProps {
  className?: string;
  size?: number;
  variant?: 'default' | 'dark' | 'light';
}

/**
 * Custom StockMind brand SVG mark:
 * Three stacked stock bars (tiering safety, cycle, and target levels)
 * intersected by an ascending replenishment trajectory curve.
 */
export function BrandMark({ className, size = 32, variant = 'default' }: BrandMarkProps) {
  const bgFill = variant === 'light' ? '#FFFFFF' : '#102A33';
  const bar1Fill = variant === 'light' ? '#006C60' : '#7DE0D2';
  const bar2Fill = variant === 'light' ? '#008C7B' : '#006C60';
  const bar3Fill = '#315AC3';
  const curveStroke = variant === 'light' ? '#102A33' : '#FFFFFF';
  const dotFill = variant === 'light' ? '#006C60' : '#FFFFFF';

  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 36 36"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      aria-hidden="true"
      className={cn('shrink-0', className)}
    >
      <rect width="36" height="36" rx="8" fill={bgFill} />
      <rect x="6" y="21" width="5.5" height="9" rx="1.5" fill={bar1Fill} />
      <rect x="14.5" y="15" width="5.5" height="15" rx="1.5" fill={bar2Fill} />
      <rect x="23" y="9" width="5.5" height="21" rx="1.5" fill={bar3Fill} />
      <path
        d="M5.5 23.5C10.5 23.5 13.5 17 18 14.5C22.5 12 26 9.5 30.5 6.5"
        stroke={curveStroke}
        strokeWidth="2.2"
        strokeLinecap="round"
      />
      <circle cx="30.5" cy="6.5" r="2.1" fill={dotFill} />
    </svg>
  );
}

export function BrandLockup({
  collapsed = false,
  className,
  subtitle = 'Inventory Intelligence',
}: {
  collapsed?: boolean;
  className?: string;
  subtitle?: string;
}) {
  return (
    <div className={cn('flex items-center gap-2.5 min-w-0', className)}>
      <BrandMark size={32} />
      {!collapsed && (
        <div className="min-w-0 leading-tight">
          <div className="text-[15px] font-semibold tracking-tight text-[#102A33] truncate">
            StockMind
          </div>
          {subtitle && (
            <div className="text-[11px] font-medium text-[#415B63] truncate">{subtitle}</div>
          )}
        </div>
      )}
    </div>
  );
}
