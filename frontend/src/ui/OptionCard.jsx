import React, { useId } from 'react';
import { Info } from 'lucide-react';
import Tooltip from './Tooltip';
import Badge from './Badge';

/**
 * OptionCard Component
 * Clean two-tier toggle card: short scannable title + concise secondary description,
 * optional hover/focus tooltip for technical detail, and optional nested child styling.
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

  return (
    <div
      className={`rounded-xl border transition-all duration-150 p-3.5 ${
        indented ? 'ml-3 sm:ml-6 border-l-[3px] border-l-teal-500/80' : ''
      } ${
        disabled
          ? 'bg-slate-50/70 dark:bg-slate-900/40 border-slate-200/80 dark:border-slate-800 opacity-70'
          : checked
          ? 'bg-gradient-to-br from-teal-50/70 to-cyan-50/30 dark:from-teal-950/35 dark:to-cyan-950/15 border-teal-400/80 dark:border-teal-700/80 shadow-2xs ring-1 ring-teal-500/15'
          : 'bg-white dark:bg-[#0e1525]/80 border-slate-200/85 dark:border-slate-800 hover:border-slate-300 dark:hover:border-slate-700 hover:shadow-2xs'
      } ${className}`}
    >
      <label
        htmlFor={inputId}
        className={`flex items-start gap-2.5 select-none ${
          disabled ? 'cursor-not-allowed' : 'cursor-pointer'
        }`}
      >
        <input
          id={inputId}
          type="checkbox"
          checked={Boolean(checked)}
          onChange={onChange}
          disabled={disabled}
          className="mt-0.5 h-4 w-4 rounded border-slate-300 dark:border-slate-700 text-teal-600 focus:ring-teal-500 focus:ring-offset-0 shrink-0"
          {...rest}
        />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-xs font-semibold text-slate-800 dark:text-slate-100 leading-snug">
              {title}
            </span>
            {badge && (
              <Badge variant={badgeVariant} size="sm">
                {badge}
              </Badge>
            )}
            {tooltip && (
              <Tooltip content={tooltip} position="top">
                <span
                  tabIndex={0}
                  onClick={(e) => {
                    e.preventDefault();
                    e.stopPropagation();
                  }}
                  className="inline-flex items-center text-slate-400 hover:text-teal-600 dark:hover:text-teal-400 cursor-help focus:outline-none"
                  aria-label="More info"
                >
                  <Info className="w-3.5 h-3.5" />
                </span>
              </Tooltip>
            )}
          </div>
          {description && (
            <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5 leading-relaxed">
              {description}
            </p>
          )}
        </div>
      </label>
      {footer && <div className="mt-1.5 pl-[26px] text-[11px] text-slate-600 dark:text-slate-400">{footer}</div>}
    </div>
  );
};

export default OptionCard;
