import React from 'react';
import pkg from '../../package.json';

/**
 * PageFooter Component
 * Ultra-slim grounded footer showing version + quick keyboard shortcut triggers
 * without duplicating Topbar server health telemetry.
 */
export const PageFooter = () => {
  const appVersion =
    typeof __APP_VERSION__ !== 'undefined'
      ? __APP_VERSION__
      : `v${pkg.version || '2.1.0'}`;

  return (
    <footer className="mt-auto border-t border-slate-200/70 dark:border-slate-800/70 bg-white/55 dark:bg-[#0a101d]/60 backdrop-blur-xs py-2.5 px-4 sm:px-6 lg:px-8 transition-colors">
      <div className="max-w-[1440px] mx-auto w-full flex items-center justify-between gap-4 text-xs text-slate-500 dark:text-slate-400">
        <span className="font-semibold text-slate-700 dark:text-slate-300">
          IMNID Hub{' '}
          <span className="font-sans tabular-nums text-slate-400 dark:text-slate-500 font-normal ml-1">
            {appVersion}
          </span>
        </span>

        <div className="hidden sm:flex items-center gap-3 text-[11px] text-slate-400 dark:text-slate-500">
          <span>
            <kbd className="px-1.5 py-0.5 rounded-md border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 font-mono text-[10px] text-slate-600 dark:text-slate-300 shadow-2xs">
              Ctrl+K
            </kbd>{' '}
            Search
          </span>
          <button
            type="button"
            onClick={() => window.dispatchEvent(new CustomEvent('imnid:open-shortcuts'))}
            className="hover:text-slate-700 dark:hover:text-slate-200 transition-colors cursor-pointer"
          >
            <kbd className="px-1.5 py-0.5 rounded-md border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 font-mono text-[10px] text-slate-600 dark:text-slate-300 shadow-2xs">
              ?
            </kbd>{' '}
            Shortcuts
          </button>
        </div>
      </div>
    </footer>
  );
};

export default PageFooter;
