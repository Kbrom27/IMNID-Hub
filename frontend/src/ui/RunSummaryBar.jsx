import React from 'react';
import { ClipboardCheck, AlertTriangle } from 'lucide-react';

/**
 * RunSummaryBar Component
 * Compact pre-flight review bar right above primary action buttons so users can verify
 * target, scope, mode, and overrides (even from collapsed sections) before running.
 */
const RunSummaryBar = ({ items = [], warnings = [], className = '' }) => {
  if ((!items || items.length === 0) && (!warnings || warnings.length === 0)) {
    return null;
  }

  return (
    <div
      className={`rounded-2xl border border-slate-200/85 dark:border-slate-800 bg-gradient-to-r from-slate-50/90 to-white dark:from-slate-900/80 dark:to-[#0e1525] px-4 py-3 shadow-2xs space-y-1.5 ${className}`}
    >
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-[11px]">
        <span className="inline-flex items-center gap-1 font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">
          <ClipboardCheck className="w-3.5 h-3.5 text-teal-600 dark:text-teal-400" />
          Run Summary:
        </span>
        {items.map((item, idx) => (
          <span
            key={`${item.label}-${idx}`}
            className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md border ${
              item.tone === 'warning'
                ? 'bg-amber-50 dark:bg-amber-950/30 text-amber-800 dark:text-amber-200 border-amber-200 dark:border-amber-800'
                : item.tone === 'accent'
                ? 'bg-teal-50 dark:bg-teal-950/30 text-teal-800 dark:text-teal-200 border-teal-200 dark:border-teal-800'
                : 'bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-300 border-slate-200 dark:border-slate-700'
            }`}
          >
            <span className="text-slate-400 dark:text-slate-500">{item.label}:</span>
            <span className="font-semibold">{item.value}</span>
          </span>
        ))}
      </div>

      {warnings.filter(Boolean).length > 0 && (
        <div className="flex flex-wrap items-center gap-2 text-[11px] text-amber-700 dark:text-amber-300">
          <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
          <span>{warnings.filter(Boolean).join(' · ')}</span>
        </div>
      )}
    </div>
  );
};

export default RunSummaryBar;
