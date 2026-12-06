import React from 'react';

/**
 * Badge / StatusPill Component
 * Props:
 * @param {'neutral' | 'success' | 'warning' | 'danger' | 'info' | 'primary'} variant (default: 'neutral')
 * @param {'sm' | 'md' | 'lg'} size (default: 'md')
 * @param {boolean} dot - Render a pulse/status dot before text (default: false)
 * @param {React.ReactNode} children - Badge content
 * @param {string} className - Additional CSS classes
 */
const Badge = ({ variant = 'neutral', size = 'md', dot = false, children, className = '' }) => {
  const sizes = {
    sm: 'text-[11px] px-2 py-0.5 gap-1',
    md: 'text-xs px-2.5 py-0.5 gap-1.5',
    lg: 'text-sm px-3 py-1 gap-2',
  };

  const primaryStyle =
    'bg-teal-50 text-teal-800 border-teal-200/90 dark:bg-teal-950/50 dark:text-teal-300 dark:border-teal-800/80';
  const successStyle =
    'bg-emerald-50 text-emerald-800 border-emerald-200/90 dark:bg-emerald-950/50 dark:text-emerald-300 dark:border-emerald-800/80';
  const warningStyle =
    'bg-amber-50 text-amber-800 border-amber-200/90 dark:bg-amber-950/50 dark:text-amber-300 dark:border-amber-800/80';
  const dangerStyle =
    'bg-rose-50 text-rose-800 border-rose-200/90 dark:bg-rose-950/50 dark:text-rose-300 dark:border-rose-800/80';
  const infoStyle =
    'bg-sky-50 text-sky-800 border-sky-200/90 dark:bg-sky-950/50 dark:text-sky-300 dark:border-sky-800/80';

  const variants = {
    neutral:
      'bg-slate-100 text-slate-700 border-slate-200/90 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-700',
    primary: primaryStyle,
    teal: primaryStyle,
    success: successStyle,
    emerald: successStyle,
    warning: warningStyle,
    amber: warningStyle,
    danger: dangerStyle,
    rose: dangerStyle,
    error: dangerStyle,
    info: infoStyle,
    sky: infoStyle,
  };

  const dotColors = {
    neutral: 'bg-slate-500',
    primary: 'bg-teal-500',
    teal: 'bg-teal-500',
    success: 'bg-emerald-500',
    emerald: 'bg-emerald-500',
    warning: 'bg-amber-500',
    amber: 'bg-amber-500',
    danger: 'bg-rose-500',
    rose: 'bg-rose-500',
    error: 'bg-rose-500',
    info: 'bg-sky-500',
    sky: 'bg-sky-500',
  };

  return (
    <span
      className={`inline-flex items-center font-medium rounded-full border ${sizes[size] || sizes.md} ${variants[variant] || variants.neutral} ${className}`}
    >
      {dot && <span className={`w-1.5 h-1.5 rounded-full flex-shrink-0 ${dotColors[variant] || dotColors.neutral}`} />}
      <span className="truncate">{children}</span>
    </span>
  );
};

export default Badge;
