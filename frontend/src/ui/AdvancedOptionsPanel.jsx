import React, { useState } from 'react';
import { SlidersHorizontal, ChevronDown, ChevronUp, RotateCcw, Info } from 'lucide-react';
import Badge from './Badge';
import Tooltip from './Tooltip';

/**
 * AdvancedOptionsPanel Component
 * High-affordance collapsible panel with a prominent left accent border,
 * clickable header bar, framed "Customize Options / Hide Options" CTA button,
 * and visible summary chips showing the configurable options inside.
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
      className={`border border-l-4 rounded-xl overflow-hidden transition-all shadow-2xs ${
        isModified
          ? 'border-amber-300/90 dark:border-amber-700/80 border-l-amber-500 bg-amber-50/25 dark:bg-amber-950/15'
          : open
          ? 'border-teal-300/85 dark:border-teal-700/80 border-l-teal-500 bg-white dark:bg-slate-900/70'
          : 'border-slate-300/85 dark:border-slate-700/90 border-l-teal-500/90 bg-white dark:bg-slate-900/60 hover:border-teal-300 dark:hover:border-teal-700'
      } ${className}`}
    >
      <div
        onClick={handleToggle}
        className={`px-4 py-3 flex flex-col gap-2 cursor-pointer select-none transition-colors ${
          isModified
            ? 'bg-amber-50/60 dark:bg-amber-950/25 hover:bg-amber-50/90 dark:hover:bg-amber-950/35'
            : 'bg-slate-50/85 dark:bg-slate-800/50 hover:bg-teal-50/55 dark:hover:bg-teal-950/25'
        }`}
      >
        <div className="flex flex-wrap items-center justify-between gap-2.5">
          <div className="flex items-center gap-2.5 min-w-0">
            <span
              className={`inline-flex items-center justify-center w-7 h-7 rounded-lg border shrink-0 ${
                isModified
                  ? 'bg-amber-100/80 dark:bg-amber-950/60 border-amber-200 dark:border-amber-800 text-amber-700 dark:text-amber-300'
                  : 'bg-teal-50 dark:bg-teal-950/50 border-teal-200/80 dark:border-teal-800/80 text-teal-600 dark:text-teal-400'
              }`}
            >
              <SlidersHorizontal className="w-3.5 h-3.5" />
            </span>

            <div className="flex flex-wrap items-center gap-2 min-w-0">
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  handleToggle();
                }}
                aria-expanded={open}
                className="text-left text-[13px] font-bold text-slate-900 dark:text-white cursor-pointer hover:text-teal-700 dark:hover:text-teal-300 transition-colors"
              >
                {title}
              </button>

              {isModified ? (
                <Badge variant="warning" size="sm">
                  Modified
                </Badge>
              ) : (
                <Badge variant="neutral" size="sm">
                  Standard Defaults
                </Badge>
              )}

              {hint && (
                <span onClick={(e) => e.stopPropagation()} className="inline-flex items-center">
                  <Tooltip content={hint} position="top" clickToggle>
                    <button
                      type="button"
                      tabIndex={0}
                      aria-label="Field description"
                      className="inline-flex items-center justify-center w-4 h-4 text-slate-400 hover:text-teal-600 dark:hover:text-teal-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-500 rounded-full cursor-pointer shrink-0 transition-colors"
                    >
                      <Info className="w-3.5 h-3.5" />
                    </button>
                  </Tooltip>
                </span>
              )}
            </div>
          </div>

          <div
            className="flex flex-wrap items-center gap-1.5"
            onClick={(e) => e.stopPropagation()}
          >
            {presets.map((preset) => (
              <button
                key={preset.label}
                type="button"
                onClick={preset.onClick}
                className={`px-2.5 py-1 rounded-lg text-[11px] font-semibold border transition-colors cursor-pointer ${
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
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-semibold text-amber-800 dark:text-amber-200 bg-amber-100/70 dark:bg-amber-900/35 border border-amber-200 dark:border-amber-800 hover:bg-amber-200/70 cursor-pointer transition-colors"
                title="Restore default settings"
              >
                <RotateCcw className="w-3 h-3" />
                Reset
              </button>
            )}

            <button
              type="button"
              onClick={handleToggle}
              aria-expanded={open}
              className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-lg text-xs font-semibold border transition-all cursor-pointer shadow-2xs ${
                open
                  ? 'bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-200 border-slate-300 dark:border-slate-600 hover:bg-slate-100 dark:hover:bg-slate-800'
                  : 'bg-teal-50 dark:bg-teal-950/60 text-teal-700 dark:text-teal-300 border-teal-300/90 dark:border-teal-700/80 hover:bg-teal-100 dark:hover:bg-teal-900/60'
              }`}
            >
              <span>{open ? 'Hide Options' : 'Customize Options'}</span>
              {open ? (
                <ChevronUp className="w-3.5 h-3.5 shrink-0" />
              ) : (
                <ChevronDown className="w-3.5 h-3.5 shrink-0" />
              )}
            </button>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-1.5 pl-9">
          {summaryChips.length > 0 ? (
            summaryChips.map((chip, idx) => (
              <span
                key={`${chip.label}-${idx}`}
                className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[11px] font-mono border ${
                  chip.modified
                    ? 'bg-amber-50 dark:bg-amber-950/50 text-amber-800 dark:text-amber-200 border-amber-300 dark:border-amber-700'
                    : 'bg-white dark:bg-slate-900/80 text-slate-700 dark:text-slate-300 border-slate-200/90 dark:border-slate-700'
                }`}
              >
                <span className="text-slate-400 dark:text-slate-500">{chip.label}:</span>
                <span className="font-semibold">{chip.value}</span>
              </span>
            ))
          ) : (
            <span className="text-[11px] text-slate-500 dark:text-slate-400">
              {open
                ? 'Configure optional settings below.'
                : 'Contains configurable options — click Customize Options to expand.'}
            </span>
          )}
        </div>
      </div>

      {open && (
        <div className="p-4 border-t border-slate-200/90 dark:border-slate-800 bg-white dark:bg-slate-900/40">
          {children}
        </div>
      )}
    </div>
  );
};

export default AdvancedOptionsPanel;
