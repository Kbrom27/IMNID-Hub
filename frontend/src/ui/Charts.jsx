import React, { useState, useMemo } from 'react';

/**
 * TrendBarAreaChart
 * Lightweight, zero-dependency, offline-safe interactive SVG chart for operational trends.
 */
export const TrendBarAreaChart = ({
  data = [],
  title,
  subtitle,
  primaryLabel = 'Success',
  middleLabel = '',
  secondaryLabel = 'Failed',
  primaryColor = 'var(--chart-teal)',
  middleColor = 'var(--chart-sky)',
  secondaryColor = 'var(--chart-rose)',
  headerAction,
  renderPointDetail,
  emptyText = 'No operational trend data recorded yet.',
  height = 188,
}) => {
  const [hoveredIdx, setHoveredIdx] = useState(null);
  const [pinnedIdx, setPinnedIdx] = useState(null);

  const safeData = useMemo(() => (Array.isArray(data) ? data : []), [data]);
  const hasValues = safeData.some(
    (d) =>
      Number(d.primary || 0) > 0 ||
      Number(d.middle || 0) > 0 ||
      Number(d.secondary || 0) > 0
  );

  const maxVal = useMemo(() => {
    const rawMax = safeData.reduce(
      (acc, d) =>
        Math.max(
          acc,
          Number(d.primary || 0) + Number(d.middle || 0) + Number(d.secondary || 0)
        ),
      0
    );
    if (rawMax <= 4) return 4;
    const magnitude = Math.pow(10, Math.floor(Math.log10(rawMax)));
    return Math.ceil(rawMax / magnitude) * magnitude;
  }, [safeData]);

  const width = 680;
  const padLeft = 36;
  const padRight = 14;
  const padTop = 14;
  const padBottom = 26;
  const plotW = width - padLeft - padRight;
  const plotH = height - padTop - padBottom;

  const focusedIdx = hoveredIdx !== null ? hoveredIdx : pinnedIdx;
  const activePoint = focusedIdx !== null && safeData[focusedIdx] ? safeData[focusedIdx] : null;

  return (
    <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-4 sm:p-5 shadow-card space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          {title && (
            <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100 tracking-tight">
              {title}
            </h3>
          )}
          {subtitle && (
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">{subtitle}</p>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex flex-wrap items-center gap-3 text-[11px] font-medium text-slate-600 dark:text-slate-300">
            <span className="inline-flex items-center gap-1.5">
              <span className="w-2.5 h-2.5 rounded-sm inline-block" style={{ backgroundColor: primaryColor }} />
              {primaryLabel}
            </span>
            {middleLabel && (
              <span className="inline-flex items-center gap-1.5">
                <span className="w-2.5 h-2.5 rounded-sm inline-block" style={{ backgroundColor: middleColor }} />
                {middleLabel}
              </span>
            )}
            <span className="inline-flex items-center gap-1.5">
              <span className="w-2.5 h-2.5 rounded-sm inline-block" style={{ backgroundColor: secondaryColor }} />
              {secondaryLabel}
            </span>
          </div>
          {headerAction && <div className="shrink-0">{headerAction}</div>}
        </div>
      </div>

      {/* Live hover / click-pinned readout strip */}
      <div className="min-h-[24px] flex flex-wrap items-center justify-between gap-2 text-[11px] font-mono tabular-nums text-slate-500 dark:text-slate-400 bg-slate-50/70 dark:bg-slate-850/70 px-3 py-1.5 rounded-lg border border-slate-100 dark:border-slate-800">
        {activePoint ? (
          renderPointDetail ? (
            renderPointDetail(activePoint)
          ) : (
            <div className="flex flex-wrap items-center gap-3 text-slate-700 dark:text-slate-200 font-semibold">
              <span>{activePoint.date || activePoint.label}</span>
              <span style={{ color: primaryColor }}>
                {primaryLabel}: {activePoint.primary}
              </span>
              {middleLabel && (
                <span style={{ color: middleColor }}>
                  {middleLabel}: {activePoint.middle || 0}
                </span>
              )}
              <span style={{ color: secondaryColor }}>
                {secondaryLabel}: {activePoint.secondary}
              </span>
              {activePoint.meta && <span className="text-slate-400 font-normal">({activePoint.meta})</span>}
            </div>
          )
        ) : (
          <span>
            {hasValues
              ? 'Hover or click any date bar to inspect daily newborns synced, successful, and rejected counts by source'
              : 'No sync records in the selected date window'}
          </span>
        )}
      </div>

      {!hasValues ? (
        <div
          className="flex items-center justify-center rounded-lg border border-dashed border-slate-200 dark:border-slate-800 text-xs text-slate-400 dark:text-slate-500"
          style={{ height }}
        >
          {emptyText}
        </div>
      ) : (
        <div className="w-full overflow-x-auto">
          <svg
            viewBox={`0 0 ${width} ${height}`}
            role="img"
            aria-label={title || 'Operational trend chart'}
            className="w-full h-auto min-w-[360px] select-none"
          >
            {/* Horizontal grid lines & Y-axis labels */}
            {[0, 0.25, 0.5, 0.75, 1].map((ratio) => {
              const y = padTop + plotH * (1 - ratio);
              const tick = Math.round(maxVal * ratio);
              return (
                <g key={ratio}>
                  <line
                    x1={padLeft}
                    y1={y}
                    x2={width - padRight}
                    y2={y}
                    className="stroke-slate-200 dark:stroke-slate-800"
                    strokeDasharray={ratio === 0 ? undefined : '3 3'}
                    strokeWidth="1"
                  />
                  <text
                    x={padLeft - 6}
                    y={y + 3.5}
                    textAnchor="end"
                    className="fill-slate-400 dark:fill-slate-500 text-[10px] font-mono"
                  >
                    {tick}
                  </text>
                </g>
              );
            })}

            {/* Stacked bars (Primary -> Middle -> Secondary) */}
            {safeData.map((d, idx) => {
              const step = plotW / Math.max(safeData.length, 1);
              const barW = Math.min(28, Math.max(6, step * 0.64));
              const cx = padLeft + step * idx + step / 2;
              const x = cx - barW / 2;

              const pVal = Math.max(0, Number(d.primary || 0));
              const mVal = Math.max(0, Number(d.middle || 0));
              const sVal = Math.max(0, Number(d.secondary || 0));
              const pH = (pVal / maxVal) * plotH;
              const mH = (mVal / maxVal) * plotH;
              const sH = (sVal / maxVal) * plotH;

              const pY = padTop + plotH - pH;
              const mY = pY - mH;
              const sY = mY - sH;
              const isFocused = focusedIdx === idx;
              const isPinned = pinnedIdx === idx;
              const showTick =
                safeData.length <= 10 ||
                idx === 0 ||
                idx === safeData.length - 1 ||
                idx % Math.ceil(safeData.length / 8) === 0;

              return (
                <g
                  key={`${d.date || d.label}-${idx}`}
                  onMouseEnter={() => setHoveredIdx(idx)}
                  onMouseLeave={() => setHoveredIdx(null)}
                  onClick={() => setPinnedIdx((prev) => (prev === idx ? null : idx))}
                  className="cursor-pointer"
                >
                  <rect
                    x={padLeft + step * idx}
                    y={padTop}
                    width={step}
                    height={plotH + padBottom}
                    fill={
                      isPinned
                        ? 'rgba(13, 148, 136, 0.14)'
                        : isFocused
                        ? 'rgba(20, 184, 166, 0.08)'
                        : 'transparent'
                    }
                    rx="4"
                  />
                  {pH > 0 && (
                    <rect
                      x={x}
                      y={pY}
                      width={barW}
                      height={pH}
                      rx="2.5"
                      fill={primaryColor}
                      opacity={focusedIdx === null || isFocused ? 0.94 : 0.45}
                    />
                  )}
                  {mH > 0 && (
                    <rect
                      x={x}
                      y={mY}
                      width={barW}
                      height={mH}
                      rx="2.5"
                      fill={middleColor}
                      opacity={focusedIdx === null || isFocused ? 0.9 : 0.45}
                    />
                  )}
                  {sH > 0 && (
                    <rect
                      x={x}
                      y={sY}
                      width={barW}
                      height={sH}
                      rx="2.5"
                      fill={secondaryColor}
                      opacity={focusedIdx === null || isFocused ? 0.95 : 0.5}
                    />
                  )}
                  {showTick && (
                    <text
                      x={cx}
                      y={height - 6}
                      textAnchor="middle"
                      className={`text-[10px] font-mono ${
                        isFocused
                          ? 'fill-teal-700 dark:fill-teal-300 font-bold'
                          : 'fill-slate-400 dark:fill-slate-500'
                      }`}
                    >
                      {d.label}
                    </text>
                  )}
                </g>
              );
            })}
          </svg>
        </div>
      )}
    </div>
  );
};

/**
 * DonutMetricChart
 * Crisp SVG multi-segment donut showing status/outcome distribution with center readout.
 */
export const DonutMetricChart = ({
  segments = [],
  centerValue = '100%',
  centerLabel = 'Success',
  title,
  subtitle,
  size = 132,
}) => {
  const safeSegments = (Array.isArray(segments) ? segments : []).filter((s) => Number(s.value || 0) >= 0);
  const total = safeSegments.reduce((acc, s) => acc + Number(s.value || 0), 0);

  const strokeWidth = 16;
  const radius = (size - strokeWidth) / 2;
  const circumference = 2 * Math.PI * radius;

  let cumulativeOffset = 0;

  return (
    <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-4 sm:p-5 shadow-card flex flex-col justify-between space-y-3 h-full">
      <div>
        {title && (
          <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100 tracking-tight">
            {title}
          </h3>
        )}
        {subtitle && (
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">{subtitle}</p>
        )}
      </div>

      <div className="flex flex-col sm:flex-row items-center gap-5 pt-1">
        <div className="relative flex items-center justify-center shrink-0" style={{ width: size, height: size }}>
          <svg
            width={size}
            height={size}
            viewBox={`0 0 ${size} ${size}`}
            role="img"
            aria-label={title || 'Status breakdown chart'}
            className="-rotate-90"
          >
            <circle
              cx={size / 2}
              cy={size / 2}
              r={radius}
              fill="none"
              className="stroke-slate-100 dark:stroke-slate-800"
              strokeWidth={strokeWidth}
            />
            {total > 0 &&
              safeSegments.map((seg, idx) => {
                const val = Number(seg.value || 0);
                if (val <= 0) return null;
                const frac = val / total;
                const dash = frac * circumference;
                const dashOffset = -cumulativeOffset;
                cumulativeOffset += dash;
                return (
                  <circle
                    key={`${seg.label}-${idx}`}
                    cx={size / 2}
                    cy={size / 2}
                    r={radius}
                    fill="none"
                    stroke={seg.color || 'var(--chart-teal)'}
                    strokeWidth={strokeWidth}
                    strokeDasharray={`${dash} ${circumference}`}
                    strokeDashoffset={dashOffset}
                    strokeLinecap="butt"
                  />
                );
              })}
          </svg>
          <div className="absolute inset-0 flex flex-col items-center justify-center text-center pointer-events-none">
            <span className="text-lg font-bold tabular-nums text-slate-900 dark:text-slate-100 leading-none">
              {centerValue}
            </span>
            <span className="text-[10px] font-semibold uppercase tracking-wider text-slate-400 mt-1">
              {centerLabel}
            </span>
          </div>
        </div>

        <div className="flex-1 w-full space-y-2 text-xs">
          {safeSegments.map((seg, idx) => {
            const val = Number(seg.value || 0);
            const pct = total > 0 ? Math.round((val / total) * 100) : 0;
            return (
              <div key={`${seg.label}-${idx}`} className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2 min-w-0">
                  <span
                    className="w-2.5 h-2.5 rounded-full shrink-0"
                    style={{ backgroundColor: seg.color || 'var(--chart-teal)' }}
                  />
                  <span className="text-slate-700 dark:text-slate-300 truncate">{seg.label}</span>
                </div>
                <div className="font-mono tabular-nums text-slate-800 dark:text-slate-200 font-semibold shrink-0">
                  {val} <span className="text-slate-400 font-normal">({pct}%)</span>
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
};

/**
 * HorizontalBreakdownChart
 * Clean proportional bar list comparing pathways, facilities, or modules
 * with optional stacked secondary segment (e.g. Newborns + Maternal/Other),
 * error indicators, legend, and header right-side action slot.
 */
export const HorizontalBreakdownChart = ({
  items = [],
  title,
  subtitle,
  valueSuffix = '',
  primaryLegend,
  secondaryLegend,
  headerAction,
  emptyText = 'No breakdown data available yet.',
}) => {
  const safeItems = Array.isArray(items) ? items : [];
  const maxVal = Math.max(
    1,
    ...safeItems.map(
      (i) => Number(i.value || 0) + Number(i.secondaryValue || 0) + Number(i.errors || 0)
    )
  );

  return (
    <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-4 sm:p-5 shadow-card space-y-3 h-full flex flex-col justify-between">
      <div className="space-y-3">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            {title && (
              <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100 tracking-tight">
                {title}
              </h3>
            )}
            {subtitle && (
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">{subtitle}</p>
            )}
          </div>
          {headerAction && <div className="shrink-0">{headerAction}</div>}
        </div>

        {(primaryLegend || secondaryLegend) && (
          <div className="flex flex-wrap items-center gap-3 text-[11px] font-medium text-slate-600 dark:text-slate-300">
            {primaryLegend && (
              <span className="inline-flex items-center gap-1.5">
                <span className="w-2.5 h-2.5 rounded-sm bg-teal-600 dark:bg-teal-400 inline-block" />
                {primaryLegend}
              </span>
            )}
            {secondaryLegend && (
              <span className="inline-flex items-center gap-1.5">
                <span className="w-2.5 h-2.5 rounded-sm bg-sky-600 dark:bg-sky-400 inline-block" />
                {secondaryLegend}
              </span>
            )}
            <span className="inline-flex items-center gap-1.5">
              <span className="w-2.5 h-2.5 rounded-sm bg-rose-600 dark:bg-rose-400 inline-block" />
              Errors
            </span>
          </div>
        )}

        {safeItems.length === 0 ? (
          <div className="py-8 text-center text-xs text-slate-400 dark:text-slate-500 rounded-lg border border-dashed border-slate-200 dark:border-slate-800">
            {emptyText}
          </div>
        ) : (
          <div className="space-y-2.5">
            {safeItems.map((item, idx) => {
              const val = Number(item.value || 0);
              const secVal = Number(item.secondaryValue || 0);
              const errs = Number(item.errors || 0);
              const displayTotal = item.displayTotal !== undefined ? item.displayTotal : val + secVal;
              const okPct = Math.min(100, (val / maxVal) * 100);
              const secPct = Math.min(100 - okPct, (secVal / maxVal) * 100);
              const errPct = Math.min(100 - okPct - secPct, (errs / maxVal) * 100);
              return (
                <div key={`${item.label}-${idx}`} className="space-y-1 text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <span
                      className="font-medium text-slate-700 dark:text-slate-200 truncate"
                      title={item.label}
                    >
                      {item.label}
                    </span>
                    <span className="font-mono tabular-nums text-slate-600 dark:text-slate-300 shrink-0 text-[11px]">
                      <strong className="text-slate-900 dark:text-slate-100">{displayTotal}</strong>
                      {valueSuffix}
                      {item.detailText && (
                        <span className="text-teal-700 dark:text-teal-400 ml-1.5">
                          ({item.detailText})
                        </span>
                      )}
                      {errs > 0 && (
                        <span className="text-rose-600 dark:text-rose-400 ml-1.5">({errs} err)</span>
                      )}
                      {item.sublabel && (
                        <span className="text-slate-400 ml-1.5">• {item.sublabel}</span>
                      )}
                    </span>
                  </div>
                  <div className="w-full h-2 rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden flex">
                    {okPct > 0 && (
                      <div
                        className="h-full bg-teal-600 dark:bg-teal-400 transition-all duration-300"
                        style={{ width: `${okPct}%` }}
                      />
                    )}
                    {secPct > 0 && (
                      <div
                        className="h-full bg-sky-600 dark:bg-sky-400 transition-all duration-300"
                        style={{ width: `${secPct}%` }}
                      />
                    )}
                    {errPct > 0 && (
                      <div
                        className="h-full bg-rose-600 dark:bg-rose-400 transition-all duration-300"
                        style={{ width: `${errPct}%` }}
                      />
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
};
