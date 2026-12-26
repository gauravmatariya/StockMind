import { useMemo, useState } from 'react';
import { BarChart3, Table2 } from 'lucide-react';
import { cn, formatDate, formatQty } from '../lib/format';
import type {
  ConfidenceLevel,
  DailyLedgerPoint,
  SkuForecastPoint,
  SkuHistoryPoint,
} from '../types/api';
import { Button } from './ui/Button';
import { Badge } from './ui/Badge';

interface MergedChartPoint {
  date: string;
  actual: number | null;
  p10: number | null;
  p50: number | null;
  p90: number | null;
  receipts: number;
  closingStock: number | null;
  isPromo: boolean;
  stockoutCensored: boolean;
}

export function ForecastChart({
  history,
  forecast,
  dailyLedger,
  cutoffDate,
  confidenceLevel,
  historyDays,
  baseUnit,
  currency,
}: {
  history: SkuHistoryPoint[];
  forecast: SkuForecastPoint[];
  dailyLedger: DailyLedgerPoint[];
  cutoffDate: string;
  confidenceLevel?: ConfidenceLevel;
  historyDays?: number;
  baseUnit?: string;
  currency: string;
}) {
  const [viewMode, setViewMode] = useState<'chart' | 'table'>('chart');
  const [activeIndex, setActiveIndex] = useState<number | null>(null);

  const hideQuantiles =
    confidenceLevel === 'insufficient' || (historyDays !== undefined && historyDays < 14);

  const points: MergedChartPoint[] = useMemo(() => {
    const map = new Map<string, MergedChartPoint>();

    for (const h of history) {
      map.set(h.date, {
        date: h.date,
        actual: Number(h.actual_sales),
        p10: null,
        p50: null,
        p90: null,
        receipts: 0,
        closingStock: null,
        isPromo: h.is_promo,
        stockoutCensored: h.stockout_censored,
      });
    }

    for (const f of forecast) {
      const existing = map.get(f.date) ?? {
        date: f.date,
        actual: null,
        p10: null,
        p50: null,
        p90: null,
        receipts: 0,
        closingStock: null,
        isPromo: false,
        stockoutCensored: false,
      };
      existing.p50 = Number(f.p50);
      existing.p10 = f.p10 !== null ? Number(f.p10) : null;
      existing.p90 = f.p90 !== null ? Number(f.p90) : null;
      map.set(f.date, existing);
    }

    for (const row of dailyLedger) {
      const existing = map.get(row.date);
      if (existing) {
        existing.receipts = Number(row.receipts_arriving);
        existing.closingStock = Number(row.closing_stock);
      } else {
        map.set(row.date, {
          date: row.date,
          actual: null,
          p10: null,
          p50: Number(row.demand),
          p90: null,
          receipts: Number(row.receipts_arriving),
          closingStock: Number(row.closing_stock),
          isPromo: false,
          stockoutCensored: false,
        });
      }
    }

    return Array.from(map.values()).sort((a, b) => a.date.localeCompare(b.date));
  }, [history, forecast, dailyLedger]);

  const width = 760;
  const height = 280;
  const padLeft = 48;
  const padRight = 20;
  const padTop = 24;
  const padBottom = 40;
  const plotW = width - padLeft - padRight;
  const plotH = height - padTop - padBottom;

  const maxY = useMemo(() => {
    let m = 10;
    for (const pt of points) {
      if (pt.actual !== null && pt.actual > m) m = pt.actual;
      if (pt.p50 !== null && pt.p50 > m) m = pt.p50;
      if (!hideQuantiles && pt.p90 !== null && pt.p90 > m) m = pt.p90;
    }
    return Math.ceil(m * 1.15);
  }, [points, hideQuantiles]);

  const xFor = (idx: number) => {
    if (points.length <= 1) return padLeft + plotW / 2;
    return padLeft + (idx / (points.length - 1)) * plotW;
  };

  const yFor = (val: number) => {
    if (maxY <= 0) return padTop + plotH;
    return padTop + plotH - (val / maxY) * plotH;
  };

  const actualPath = useMemo(() => {
    const segs: string[] = [];
    points.forEach((pt, idx) => {
      if (pt.actual === null) return;
      const cmd = segs.length === 0 ? 'M' : 'L';
      segs.push(`${cmd}${xFor(idx).toFixed(1)},${yFor(pt.actual).toFixed(1)}`);
    });
    return segs.join(' ');
  }, [points, maxY]);

  const p50Path = useMemo(() => {
    const segs: string[] = [];
    points.forEach((pt, idx) => {
      if (pt.p50 === null) return;
      const cmd = segs.length === 0 ? 'M' : 'L';
      segs.push(`${cmd}${xFor(idx).toFixed(1)},${yFor(pt.p50).toFixed(1)}`);
    });
    return segs.join(' ');
  }, [points, maxY]);

  const bandPath = useMemo(() => {
    if (hideQuantiles) return '';
    const upper: string[] = [];
    const lower: string[] = [];
    points.forEach((pt, idx) => {
      if (pt.p10 === null || pt.p90 === null) return;
      const x = xFor(idx).toFixed(1);
      upper.push(`${x},${yFor(pt.p90).toFixed(1)}`);
      lower.unshift(`${x},${yFor(pt.p10).toFixed(1)}`);
    });
    if (upper.length < 2) return '';
    return `M${upper.join(' L')} L${lower.join(' L')} Z`;
  }, [points, maxY, hideQuantiles]);

  const cutoffIndex = useMemo(() => {
    const exact = points.findIndex((p) => p.date >= cutoffDate);
    return exact === -1 ? points.length - 1 : exact;
  }, [points, cutoffDate]);

  const activePoint =
    activeIndex !== null && activeIndex >= 0 && activeIndex < points.length
      ? points[activeIndex]
      : null;

  const yTicks = [0, Math.round(maxY * 0.5), maxY];

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-3 text-xs text-[#415B63]">
          <span className="inline-flex items-center gap-1.5">
            <span className="h-0.5 w-4 bg-[#102A33] inline-block" /> Actual sales
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-0.5 w-4 bg-[#315AC3] border-b border-dashed border-[#315AC3] inline-block" />{' '}
            Forecast P50
          </span>
          {!hideQuantiles ? (
            <span className="inline-flex items-center gap-1.5">
              <span className="h-3 w-4 rounded-xs bg-[#315AC3]/20 border border-[#315AC3]/40 inline-block" />{' '}
              P10–P90 band
            </span>
          ) : (
            <Badge tone="amber">Quantile bands hidden (&lt; 14d history)</Badge>
          )}
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full bg-[#006C60] inline-block" /> Scheduled
            receipt
          </span>
        </div>

        <Button
          variant="outline"
          size="sm"
          onClick={() => setViewMode((m) => (m === 'chart' ? 'table' : 'chart'))}
          aria-pressed={viewMode === 'table'}
        >
          {viewMode === 'chart' ? (
            <>
              <Table2 className="h-3.5 w-3.5" />
              Data table
            </>
          ) : (
            <>
              <BarChart3 className="h-3.5 w-3.5" />
              Chart view
            </>
          )}
        </Button>
      </div>

      {points.length === 0 ? (
        <div className="rounded-lg border border-[#D5E0DD] bg-[#F5F8F7] p-6 text-center text-sm text-[#415B63]">
          No historical sales or forecast observations returned for this SKU.
        </div>
      ) : viewMode === 'chart' ? (
        <div className="space-y-2 animate-sm-fade-up">
          <div className="relative w-full overflow-hidden rounded-lg border border-[#EDF3F1] bg-[#FAFDFC] p-2">
            {activePoint && (
              <div
                aria-hidden="true"
                className={cn(
                  'pointer-events-none hidden sm:block absolute top-3 z-10 rounded-lg border border-[#D5E0DD] bg-white/95 backdrop-blur-xs px-3 py-2 shadow-md text-[11px] text-[#25434D] tabular-nums space-y-0.5',
                  activeIndex !== null && activeIndex > points.length * 0.6
                    ? 'left-4'
                    : 'right-4'
                )}
              >
                <div className="font-semibold text-[#102A33]">{formatDate(activePoint.date)}</div>
                {activePoint.actual !== null && (
                  <div>
                    Actual: <strong>{formatQty(activePoint.actual, baseUnit, currency)}</strong>
                  </div>
                )}
                {activePoint.p50 !== null && (
                  <div>
                    P50:{' '}
                    <strong className="text-[#315AC3]">
                      {formatQty(activePoint.p50, baseUnit, currency)}
                    </strong>
                    {!hideQuantiles && activePoint.p10 !== null && activePoint.p90 !== null
                      ? ` (${formatQty(activePoint.p10, undefined, currency)}–${formatQty(
                          activePoint.p90,
                          undefined,
                          currency
                        )})`
                      : ''}
                  </div>
                )}
                {activePoint.closingStock !== null && (
                  <div>
                    Closing:{' '}
                    <strong
                      className={activePoint.closingStock < 0 ? 'text-[#B32635]' : 'text-[#006C60]'}
                    >
                      {formatQty(activePoint.closingStock, baseUnit, currency)}
                    </strong>
                  </div>
                )}
              </div>
            )}
            <svg
              viewBox={`0 0 ${width} ${height}`}
              role="img"
              aria-label="Actual sales history and P10 to P90 forecast trajectory"
              className="w-full h-auto block select-none"
              onMouseLeave={() => setActiveIndex(null)}
            >
              {/* Horizontal Grid Lines */}
              {yTicks.map((tick) => {
                const y = yFor(tick);
                return (
                  <g key={tick}>
                    <line
                      x1={padLeft}
                      y1={y}
                      x2={width - padRight}
                      y2={y}
                      stroke="#E2ECE9"
                      strokeWidth="1"
                    />
                    <text
                      x={padLeft - 8}
                      y={y + 4}
                      textAnchor="end"
                      className="fill-[#415B63] text-[11px] tabular-nums"
                    >
                      {tick}
                    </text>
                  </g>
                );
              })}

              {/* Uncertainty Band */}
              {bandPath && (
                <path
                  d={bandPath}
                  fill="#315AC3"
                  fillOpacity="0.14"
                  className="transition-opacity duration-300"
                />
              )}

              {/* Cutoff Vertical Marker */}
              {cutoffIndex >= 0 && (
                <g>
                  <line
                    x1={xFor(cutoffIndex)}
                    y1={padTop}
                    x2={xFor(cutoffIndex)}
                    y2={padTop + plotH}
                    stroke="#875000"
                    strokeWidth="1.5"
                    strokeDasharray="4 4"
                  />
                  <text
                    x={Math.min(width - 90, Math.max(padLeft + 4, xFor(cutoffIndex) + 5))}
                    y={padTop + 12}
                    className="fill-[#875000] text-[10px] font-medium"
                  >
                    Cutoff {formatDate(cutoffDate)}
                  </text>
                </g>
              )}

              {/* Actual Sales Line */}
              {actualPath && (
                <path
                  d={actualPath}
                  pathLength={1000}
                  fill="none"
                  stroke="#102A33"
                  strokeWidth="2.2"
                  strokeLinejoin="round"
                  strokeLinecap="round"
                  className="animate-sm-line-draw"
                />
              )}

              {/* Forecast P50 Line */}
              {p50Path && (
                <path
                  d={p50Path}
                  fill="none"
                  stroke="#315AC3"
                  strokeWidth="2.2"
                  strokeDasharray="5 3"
                  strokeLinejoin="round"
                  strokeLinecap="round"
                />
              )}

              {/* Scheduled Receipt Markers & Interactive Hover Columns */}
              {points.map((pt, idx) => {
                const cx = xFor(idx);
                const step = points.length > 1 ? plotW / (points.length - 1) : plotW;
                const isActive = activeIndex === idx;
                return (
                  <g key={pt.date}>
                    {pt.receipts > 0 && (
                      <g>
                        <circle
                          cx={cx}
                          cy={padTop + plotH + 10}
                          r={4.5}
                          fill="#006C60"
                          stroke="#FFFFFF"
                          strokeWidth="1.5"
                        />
                        <title>
                          {formatDate(pt.date)}: Scheduled receipt {formatQty(pt.receipts, baseUnit, currency)}
                        </title>
                      </g>
                    )}

                    {isActive && (
                      <g>
                        <line
                          x1={cx}
                          y1={padTop}
                          x2={cx}
                          y2={padTop + plotH}
                          stroke="#006C60"
                          strokeWidth="1.2"
                        />
                        {pt.actual !== null && (
                          <circle
                            cx={cx}
                            cy={yFor(pt.actual)}
                            r={4}
                            fill="#102A33"
                            stroke="#FFFFFF"
                            strokeWidth="1.5"
                          />
                        )}
                        {pt.p50 !== null && (
                          <circle
                            cx={cx}
                            cy={yFor(pt.p50)}
                            r={4}
                            fill="#315AC3"
                            stroke="#FFFFFF"
                            strokeWidth="1.5"
                          />
                        )}
                      </g>
                    )}

                    <rect
                      x={cx - step / 2}
                      y={padTop}
                      width={Math.max(step, 8)}
                      height={plotH + 18}
                      fill="transparent"
                      className="cursor-crosshair"
                      tabIndex={0}
                      aria-label={`${formatDate(pt.date)}: actual ${pt.actual ?? 'none'}, forecast ${pt.p50 ?? 'none'}`}
                      onMouseEnter={() => setActiveIndex(idx)}
                      onFocus={() => setActiveIndex(idx)}
                      onClick={() => setActiveIndex(idx)}
                    />
                  </g>
                );
              })}

              {/* X-axis start / cutoff / end labels */}
              {points[0] && (
                <text
                  x={padLeft}
                  y={height - 6}
                  textAnchor="start"
                  className="fill-[#415B63] text-[10px] tabular-nums"
                >
                  {formatDate(points[0].date)}
                </text>
              )}
              {points[points.length - 1] && points.length > 1 && (
                <text
                  x={width - padRight}
                  y={height - 6}
                  textAnchor="end"
                  className="fill-[#415B63] text-[10px] tabular-nums"
                >
                  {formatDate(points[points.length - 1]?.date)}
                </text>
              )}
            </svg>
          </div>

          {/* Interactive Inspection Bar */}
          <div className="min-h-10 rounded-lg border border-[#EDF3F1] bg-[#F5F8F7] px-3 py-2 text-xs text-[#25434D] flex flex-wrap items-center justify-between gap-2 tabular-nums">
            {activePoint ? (
              <>
                <span className="font-semibold text-[#102A33]">{formatDate(activePoint.date)}</span>
                <div className="flex flex-wrap items-center gap-4">
                  {activePoint.actual !== null && (
                    <span>
                      Actual:{' '}
                      <strong>{formatQty(activePoint.actual, baseUnit, currency)}</strong>
                      {activePoint.stockoutCensored && ' (stockout-censored)'}
                      {activePoint.isPromo && ' (promo)'}
                    </span>
                  )}
                  {activePoint.p50 !== null && (
                    <span>
                      Forecast P50:{' '}
                      <strong className="text-[#315AC3]">
                        {formatQty(activePoint.p50, baseUnit, currency)}
                      </strong>
                    </span>
                  )}
                  {!hideQuantiles && activePoint.p10 !== null && activePoint.p90 !== null && (
                    <span>
                      P10–P90: {formatQty(activePoint.p10, undefined, currency)} –{' '}
                      {formatQty(activePoint.p90, baseUnit, currency)}
                    </span>
                  )}
                  {activePoint.receipts > 0 && (
                    <span className="text-[#006C60] font-medium">
                      Receipt: +{formatQty(activePoint.receipts, baseUnit, currency)}
                    </span>
                  )}
                  {activePoint.closingStock !== null && (
                    <span>
                      Closing stock:{' '}
                      <strong
                        className={activePoint.closingStock < 0 ? 'text-[#B32635]' : 'text-[#102A33]'}
                      >
                        {formatQty(activePoint.closingStock, baseUnit, currency)}
                      </strong>
                    </span>
                  )}
                </div>
              </>
            ) : (
              <span className="text-[#415B63]">
                Hover, tap, or tab across the chart timeline to inspect daily actuals, P10–P90
                intervals, and scheduled receipts.
              </span>
            )}
          </div>
        </div>
      ) : (
        <div className="max-h-80 overflow-auto rounded-lg border border-[#D5E0DD] animate-sm-fade-up">
          <table className="w-full text-left text-xs tabular-nums border-collapse">
            <thead className="sticky top-0 bg-[#EDF3F1] text-[#25434D] border-b border-[#D5E0DD]">
              <tr>
                <th className="px-3 py-2 font-semibold">Date</th>
                <th className="px-3 py-2 font-semibold text-right">Actual</th>
                <th className="px-3 py-2 font-semibold text-right">P10</th>
                <th className="px-3 py-2 font-semibold text-right">P50</th>
                <th className="px-3 py-2 font-semibold text-right">P90</th>
                <th className="px-3 py-2 font-semibold text-right">Receipts</th>
                <th className="px-3 py-2 font-semibold text-right">Closing Stock</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#EDF3F1]">
              {points.map((pt) => (
                <tr key={pt.date} className="hover:bg-[#F5F8F7]">
                  <td className="px-3 py-1.5 font-medium text-[#102A33] whitespace-nowrap">
                    {formatDate(pt.date)}
                  </td>
                  <td className="px-3 py-1.5 text-right">
                    {pt.actual !== null ? formatQty(pt.actual, undefined, currency) : '—'}
                  </td>
                  <td className="px-3 py-1.5 text-right">
                    {!hideQuantiles && pt.p10 !== null ? formatQty(pt.p10, undefined, currency) : '—'}
                  </td>
                  <td className="px-3 py-1.5 text-right font-medium text-[#315AC3]">
                    {pt.p50 !== null ? formatQty(pt.p50, undefined, currency) : '—'}
                  </td>
                  <td className="px-3 py-1.5 text-right">
                    {!hideQuantiles && pt.p90 !== null ? formatQty(pt.p90, undefined, currency) : '—'}
                  </td>
                  <td className="px-3 py-1.5 text-right text-[#006C60]">
                    {pt.receipts > 0 ? `+${formatQty(pt.receipts, undefined, currency)}` : '—'}
                  </td>
                  <td
                    className={`px-3 py-1.5 text-right font-medium ${
                      pt.closingStock !== null && pt.closingStock < 0 ? 'text-[#B32635]' : ''
                    }`}
                  >
                    {pt.closingStock !== null ? formatQty(pt.closingStock, undefined, currency) : '—'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
