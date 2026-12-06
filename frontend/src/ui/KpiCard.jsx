import React from 'react';
import Skeleton from './Skeleton';

/**
 * KpiCard Component
 * High-legibility operational KPI metric card.
 *
 * Props:
 * @param {string} title - Card title / label (uppercase tracking-wider)
 * @param {string | number} value - Main metric value (rendered in 32-36px tabular figures)
 * @param {React.ReactNode} subtext - Descriptive context (e.g. "98.2% success rate")
 * @param {React.ReactNode} icon - Leading icon
 * @param {'teal' | 'emerald' | 'blue' | 'rose' | 'amber' | 'slate'} variant - Accent color scheme
 * @param {boolean} loading - Displays skeleton loader when true
 * @param {React.ReactNode} badge - Optional badge / indicator on top-right
 * @param {string} className
 */
export const KpiCard = ({
  title,
  value,
  subtext,
  icon,
  variant = 'teal',
  loading = false,
  badge,
  className = '',
}) => {
  const skyIcon = 'bg-sky-50 dark:bg-sky-950/60 text-sky-600 dark:text-sky-400 border-sky-200 dark:border-sky-900';
  const iconVariants = {
    teal: 'bg-teal-50 dark:bg-teal-950/60 text-teal-600 dark:text-teal-400 border-teal-200 dark:border-teal-900',
    emerald: 'bg-emerald-50 dark:bg-emerald-950/60 text-emerald-600 dark:text-emerald-400 border-emerald-200 dark:border-emerald-900',
    sky: skyIcon,
    blue: skyIcon,
    rose: 'bg-rose-50 dark:bg-rose-950/60 text-rose-600 dark:text-rose-400 border-rose-200 dark:border-rose-900',
    amber: 'bg-amber-50 dark:bg-amber-950/60 text-amber-600 dark:text-amber-400 border-amber-200 dark:border-amber-900',
    slate: 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 border-slate-200 dark:border-slate-700',
  };

  const textVariants = {
    teal: 'text-teal-700 dark:text-teal-300',
    emerald: 'text-emerald-700 dark:text-emerald-300',
    sky: 'text-sky-700 dark:text-sky-300',
    blue: 'text-sky-700 dark:text-sky-300',
    rose: 'text-rose-700 dark:text-rose-300',
    amber: 'text-amber-700 dark:text-amber-300',
    slate: 'text-slate-900 dark:text-slate-100',
  };

  const topAccentVariants = {
    teal: 'before:bg-teal-500/80 dark:before:bg-teal-400/80',
    emerald: 'before:bg-emerald-500/80 dark:before:bg-emerald-400/80',
    sky: 'before:bg-sky-500/80 dark:before:bg-sky-400/80',
    blue: 'before:bg-sky-500/80 dark:before:bg-sky-400/80',
    rose: 'before:bg-rose-500/80 dark:before:bg-rose-400/80',
    amber: 'before:bg-amber-500/80 dark:before:bg-amber-400/80',
    slate: 'before:bg-slate-400/60 dark:before:bg-slate-600/80',
  };

  if (loading) {
    return (
      <div className={`p-5 sm:p-6 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-xs min-h-[110px] flex flex-col justify-between ${className}`}>
        <div className="flex items-center justify-between">
          <Skeleton variant="text" width={100} height={14} />
          <Skeleton variant="circle" width={36} height={36} />
        </div>
        <Skeleton variant="text" width={120} height={36} />
      </div>
    );
  }

  return (
    <div
      className={`relative overflow-hidden p-5 sm:p-6 rounded-xl border border-slate-200/90 dark:border-slate-800 hover:border-slate-300 dark:hover:border-slate-700 bg-white dark:bg-slate-900 shadow-xs hover:shadow-sm transition-all min-h-[110px] flex flex-col justify-between before:content-[''] before:absolute before:top-0 before:left-0 before:right-0 before:h-[2px] ${topAccentVariants[variant] || topAccentVariants.slate} ${className}`}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs sm:text-sm font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400 truncate">
          {title}
        </span>
        <div className="flex items-center gap-1.5 flex-shrink-0">
          {badge}
          {icon && (
            <div
              className={`w-9 h-9 rounded-lg flex items-center justify-center border flex-shrink-0 ${
                iconVariants[variant] || iconVariants.slate
              }`}
            >
              {icon}
            </div>
          )}
        </div>
      </div>

      <div className="flex items-baseline gap-2.5 mt-2">
        <div className={`text-2xl sm:text-[32px] font-bold tabular-nums leading-none tracking-tight ${textVariants[variant] || textVariants.slate}`}>
          {value ?? '—'}
        </div>
        {subtext && (
          <span className="text-sm font-semibold tabular-nums text-slate-500 dark:text-slate-400">
            {subtext}
          </span>
        )}
      </div>
    </div>
  );
};

export default KpiCard;

