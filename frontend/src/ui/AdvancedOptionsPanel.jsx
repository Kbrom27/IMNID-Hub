import React, { useState } from 'react';
import { SlidersHorizontal, ChevronDown, ChevronRight, RotateCcw } from 'lucide-react';
import Badge from './Badge';

/**
 * AdvancedOptionsPanel Component
 * Replaces opaque collapsed accordions by always showing active summary chips,
 * a clear 1-line purpose hint, optional Standard/Preset quick modes, a "Modified" indicator,
 * and a 1-click Reset button.
 */
const AdvancedOptionsPanel = ({
  title = 'Advanced Options',
  hint,
  summaryChips = [],
  isModified = false,
  onReset,
  presets = [],
  isOpen: controlledOpen,
  onToggle,
  defaultOpen = false,
  children,
  className = '',
}) => {
  const [internalOpen, setInternalOpen] = useState(Boolean(defaultOpen || isModified));
  const isControlled = typeof controlledOpen === 'boolean';
  const open = isControlled ? controlledOpen : internalOpen;

  const handleToggle = () => {
    const next = !open;
    if (!isControlled) setInternalOpen(next);
    if (onToggle) onToggle(next);
  };

  return (
    <div
      className={`border rounded-2xl overflow-hidden transition-all shadow-2xs ${
        isModified
          ? 'border-amber-300/90 dark:border-amber-700/80 bg-amber-50/20 dark:bg-amber-950/10'
          : 'border-slate-200/85 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-900/40'
      } ${className}`}
    >
      <div className="px-3.5 py-2.5 flex flex-col gap-2 bg-slate-50/90 dark:bg-slate-800/40">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <button
            type="button"
            onClick={handleToggle}
            aria-expanded={open}
            className="flex items-center gap-2 text-left text-xs font-semibold text-slate-800 dark:text-slate-200 cursor-pointer hover:text-teal-700 dark:hover:text-teal-300 transition-colors"
          >
            {open ? (
              <ChevronDown className="w-3.5 h-3.5 text-teal-600 shrink-0" />
            ) : (
              <ChevronRight className="w-3.5 h-3.5 text-slate-400 shrink-0" />
            )}
            <SlidersHorizontal className="w-3.5 h-3.5 text-teal-600 shrink-0" />
            <span>{title}</span>
            {isModified ? (
              <Badge variant="warning" size="sm">
                Modified
              </Badge>
            ) : (
              <Badge variant="neutral" size="sm">
                Standard Defaults
              </Badge>
            )}
          </button>

          <div className="flex flex-wrap items-center gap-1.5">
            {presets.map((preset) => (
              <button
                key={preset.label}
                type="button"
                onClick={preset.onClick}
                className={`px-2 py-0.5 rounded-md text-[11px] font-semibold border transition-colors cursor-pointer ${
                  preset.active
                    ? 'bg-teal-600 text-white border-teal-600'
                    : 'bg-white dark:bg-slate-900 text-slate-600 dark:text-slate-300 border-slate-200 dark:border-slate-700 hover:border-teal-400'
                }`}
              >
                {preset.label}
              </button>
            ))}

            {isModified && onReset && (
              <button
                type="button"
                onClick={onReset}
                className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[11px] font-semibold text-amber-700 dark:text-amber-300 hover:bg-amber-100/70 dark:hover:bg-amber-900/30 cursor-pointer"
                title="Restore default settings"
              >
                <RotateCcw className="w-3 h-3" />
                Reset
              </button>
            )}

            <button
              type="button"
              onClick={handleToggle}
              className="px-2 py-0.5 text-[11px] font-semibold text-teal-700 dark:text-teal-400 hover:underline cursor-pointer"
            >
              {open ? 'Hide' : 'Customize'}
            </button>
          </div>
        </div>

        {(hint || summaryChips.length > 0) && (
          <div className="flex flex-wrap items-center justify-between gap-2 pl-6">
            {hint && (
              <span className="text-[11px] text-slate-500 dark:text-slate-400">{hint}</span>
            )}
            {summaryChips.length > 0 && (
              <div className="flex flex-wrap items-center gap-1.5">
                {summaryChips.map((chip, idx) => (
                  <span
                    key={`${chip.label}-${idx}`}
                    className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[10px] font-mono border ${
                      chip.modified
                        ? 'bg-amber-50 dark:bg-amber-950/40 text-amber-800 dark:text-amber-200 border-amber-200 dark:border-amber-800'
                        : 'bg-white dark:bg-slate-900/70 text-slate-600 dark:text-slate-300 border-slate-200 dark:border-slate-700'
                    }`}
                  >
                    <span className="text-slate-400 dark:text-slate-500">{chip.label}:</span>
                    <span className="font-semibold">{chip.value}</span>
                  </span>
                ))}
              </div>
            )}
          </div>
        )}
      </div>

      {open && (
        <div className="p-3.5 border-t border-slate-200/80 dark:border-slate-800 bg-white/70 dark:bg-slate-900/30">
          {children}
        </div>
      )}
    </div>
  );
};

export default AdvancedOptionsPanel;
