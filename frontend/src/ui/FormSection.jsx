import React from 'react';

/**
 * FormSection Component
 * Visually groups related fields inside a page into clean, scannable sections
 * with an optional numbered step badge, icon, title, and right-aligned header actions
 * (such as quick date presets or reload controls).
 */
const FormSection = ({
  step,
  title,
  icon,
  badge,
  action,
  children,
  className = '',
}) => {
  return (
    <section
      className={`rounded-xl border border-slate-200/80 dark:border-slate-800/80 bg-slate-50/45 dark:bg-slate-900/30 p-4 space-y-4 ${className}`}
    >
      {(title || action) && (
        <div className="flex flex-wrap items-center justify-between gap-2 pb-2.5 border-b border-slate-200/75 dark:border-slate-800/80">
          <div className="flex items-center gap-2 min-w-0">
            {step != null && (
              <span className="inline-flex items-center justify-center w-5 h-5 rounded-md bg-teal-600/10 dark:bg-teal-500/15 border border-teal-500/25 text-[11px] font-bold text-teal-700 dark:text-teal-300 shrink-0">
                {step}
              </span>
            )}
            {icon && <span className="text-teal-600 dark:text-teal-400 shrink-0">{icon}</span>}
            {title && (
              <h3 className="text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-200">
                {title}
              </h3>
            )}
            {badge}
          </div>
          {action && <div className="flex flex-wrap items-center gap-1.5">{action}</div>}
        </div>
      )}
      {children}
    </section>
  );
};

export default FormSection;
