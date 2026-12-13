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
  const skyIcon = 'bg-gradient-to-br from-sky-500/15 to-cyan-500/10 text-sky-600 dark:text-sky-400 border-sky-200/80 dark:border-sky-800/80';
  const iconVariants = {
    teal: 'bg-gradient-to-br from-teal-500/15 to-cyan-500/10 text-teal-600 dark:text-teal-400 border-teal-200/80 dark:border-teal-800/80',
    emerald: 'bg-gradient-to-br from-emerald-500/15 to-teal-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-200/80 dark:border-emerald-800/80',
    sky: skyIcon,
    blue: skyIcon,
    rose: 'bg-gradient-to-br from-rose-500/15 to-pink-500/10 text-rose-600 dark:text-rose-400 border-rose-200/80 dark:border-rose-800/80',
    amber: 'bg-gradient-to-br from-amber-500/15 to-orange-500/10 text-amber-600 dark:text-amber-400 border-amber-200/80 dark:border-amber-800/80',
    slate: 'bg-gradient-to-br from-slate-200/70 to-slate-100/60 dark:from-slate-800 dark:to-slate-800/60 text-slate-600 dark:text-slate-300 border-slate-200/80 dark:border-slate-700',
  };

  const textVariants = {
    teal: 'text-teal-700 dark:text-teal-300',
    emerald: 'text-emerald-700 dark:text-emerald-300',
    sky: 'text-sky-700 dark:text-sky-300',
    blue: 'text-sky-700 dark:text-sky-300',
    rose: 'text-rose-600 dark:text-rose-300',
    amber: 'text-amber-700 dark:text-amber-300',
    slate: 'text-slate-900 dark:text-white',
  };

  const cornerGlowVariants = {
    teal: 'from-teal-500/[0.09] via-transparent to-transparent dark:from-teal-400/[0.12]',
    emerald: 'from-emerald-500/[0.09] via-transparent to-transparent dark:from-emerald-400/[0.12]',
    sky: 'from-sky-500/[0.09] via-transparent to-transparent dark:from-sky-400/[0.12]',
    blue: 'from-blue-500/[0.09] via-transparent to-transparent dark:from-blue-400/[0.12]',
    rose: 'from-rose-500/[0.09] via-transparent to-transparent dark:from-rose-400/[0.12]',
    amber: 'from-amber-500/[0.09] via-transparent to-transparent dark:from-amber-400/[0.12]',
    slate: 'from-slate-400/[0.07] via-transparent to-transparent dark:from-slate-500/[0.09]',
  };

  const topAccentVariants = {
    teal: 'before:from-teal-400 before:to-cyan-500',
    emerald: 'before:from-emerald-400 before:to-teal-500',
    sky: 'before:from-sky-400 before:to-blue-500',
    blue: 'before:from-blue-400 before:to-indigo-500',
    rose: 'before:from-rose-400 before:to-pink-500',
    amber: 'before:from-amber-400 before:to-orange-500',
    slate: 'before:from-slate-300 before:to-slate-400 dark:before:from-slate-600 dark:before:to-slate-700',
  };

  if (loading) {
    return (
      <div className={`p-5 sm:p-6 rounded-2xl border border-slate-200/80 dark:border-slate-800 bg-white dark:bg-[#0e1525] shadow-card min-h-[120px] flex flex-col justify-between ${className}`}>
        <div className="flex items-center justify-between">
          <Skeleton variant="text" width={100} height={14} />
          <Skeleton variant="circle" width={40} height={40} />
        </div>
        <Skeleton variant="text" width={120} height={36} />
      </div>
    );
  }

  return (
    <div
      className={`group relative overflow-hidden p-5 sm:p-6 rounded-2xl border border-slate-200/80 dark:border-slate-800/90 hover:border-slate-300/90 dark:hover:border-slate-700 bg-white dark:bg-[#0e1525] bg-gradient-to-bl ${cornerGlowVariants[variant] || cornerGlowVariants.slate} shadow-card hover:shadow-card-hover hover:-translate-y-0.5 transition-all duration-200 min-h-[120px] flex flex-col justify-between before:content-[''] before:absolute before:top-0 before:left-0 before:right-0 before:h-[2.5px] before:bg-gradient-to-r ${topAccentVariants[variant] || topAccentVariants.slate} ${className}`}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="text-[11.5px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400 truncate">
          {title}
        </span>
        <div className="flex items-center gap-1.5 flex-shrink-0">
          {badge}
          {icon && (
            <div
              className={`w-10 h-10 rounded-xl flex items-center justify-center border flex-shrink-0 shadow-2xs group-hover:scale-105 transition-transform ${
                iconVariants[variant] || iconVariants.slate
              }`}
            >
              {icon}
            </div>
          )}
        </div>
      </div>

      <div className="flex items-baseline gap-2.5 mt-3">
        <div className={`text-3xl sm:text-[34px] font-extrabold tabular-nums leading-none tracking-tight ${textVariants[variant] || textVariants.slate}`}>
          {value ?? '—'}
        </div>
        {subtext && (
          <span className="text-xs font-bold tabular-nums px-2 py-0.5 rounded-full bg-slate-100/90 dark:bg-slate-800/90 text-slate-600 dark:text-slate-300 border border-slate-200/70 dark:border-slate-700/70">
            {subtext}
          </span>
        )}
      </div>
    </div>
  );
};

export default KpiCard;

