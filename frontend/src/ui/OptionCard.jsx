import React, { useId } from 'react';
import { Info } from 'lucide-react';
import Tooltip from './Tooltip';
import Badge from './Badge';

/**
 * OptionCard Component
 * Compact, uniform-height toggle card: short scannable title + optional badge,
 * with full explanation tucked cleanly into a click/hover (i) info icon.
 */
const OptionCard = ({
  id,
  title,
  description,
  tooltip,
  badge,
  badgeVariant = 'neutral',
  checked,
  onChange,
  disabled = false,
  indented = false,
  footer,
  className = '',
  ...rest
}) => {
  const generatedId = useId();
  const inputId = id || generatedId;
  const helpContent =
    tooltip && description && tooltip !== description
      ? `${description} ${tooltip}`
      : tooltip || description;

  return (
    <div
      className={`h-full flex flex-col justify-between rounded-xl border transition-all duration-150 px-3.5 py-2.5 ${
        indented ? 'ml-3 sm:ml-6 border-l-[3px] border-l-teal-500/80' : ''
      } ${
        disabled
          ? 'bg-slate-50/70 dark:bg-slate-900/40 border-slate-200/80 dark:border-slate-800 opacity-70'
          : checked
          ? 'bg-gradient-to-br from-teal-50/70 to-cyan-50/30 dark:from-teal-950/35 dark:to-cyan-950/15 border-teal-400/80 dark:border-teal-700/80 shadow-2xs ring-1 ring-teal-500/15'
          : 'bg-white dark:bg-[#0e1525]/80 border-slate-200/85 dark:border-slate-800 hover:border-slate-300 dark:hover:border-slate-700 hover:shadow-2xs'
      } ${className}`}
    >
      <div className="flex items-center gap-2.5 min-h-[22px]">
        <label
          htmlFor={inputId}
          className={`flex items-center gap-2.5 min-w-0 flex-1 select-none ${
            disabled ? 'cursor-not-allowed' : 'cursor-pointer'
          }`}
        >
          <input
            id={inputId}
            type="checkbox"
            checked={Boolean(checked)}
            onChange={onChange}
            disabled={disabled}
            className="h-4 w-4 rounded border-slate-300 dark:border-slate-700 text-teal-600 focus:ring-teal-500 focus:ring-offset-0 shrink-0"
            {...rest}
          />
          <span className="text-xs sm:text-[13px] font-semibold text-slate-800 dark:text-slate-100 leading-snug truncate">
            {title}
          </span>
        </label>
        <div className="flex items-center gap-1.5 shrink-0">
          {badge && (
            <Badge variant={badgeVariant} size="sm">
              {badge}
            </Badge>
          )}
          {helpContent && (
            <Tooltip content={helpContent} position="top" clickToggle>
              <button
                type="button"
                tabIndex={0}
                className="inline-flex items-center justify-center w-4 h-4 text-slate-400 hover:text-teal-600 dark:hover:text-teal-400 cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-500 rounded-full transition-colors"
                aria-label="Field description"
              >
                <Info className="w-3.5 h-3.5" />
              </button>
            </Tooltip>
          )}
        </div>
      </div>
      {footer && <div className="mt-2 pt-2 border-t border-slate-200/60 dark:border-slate-800/80 text-[11px] text-slate-600 dark:text-slate-400">{footer}</div>}
    </div>
  );
};

export default OptionCard;
