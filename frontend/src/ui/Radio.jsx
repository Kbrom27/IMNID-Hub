import React from 'react';
import { Info } from 'lucide-react';
import Tooltip from './Tooltip';

/**
 * Radio Component
 * Accessible styled radio button with optional card style and click/hover (i) description icon.
 */
const Radio = React.forwardRef(
  (
    {
      id,
      name,
      value,
      label,
      description,
      tooltip,
      checked,
      onChange,
      card = false,
      disabled = false,
      className = '',
      ...rest
    },
    ref,
  ) => {
    const helpContent = tooltip || description;

    if (card) {
      return (
        <div
          className={`flex items-center justify-between gap-2.5 px-3.5 py-2.5 rounded-xl border transition-all ${
            disabled ? 'opacity-50 cursor-not-allowed' : ''
          } ${
            checked
              ? 'border-teal-500 bg-teal-50/50 dark:bg-teal-950/40 ring-1 ring-teal-500/30'
              : 'border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 hover:bg-slate-50 dark:hover:bg-slate-800/60'
          } ${className}`}
        >
          <label
            htmlFor={id}
            className={`flex items-center gap-2.5 min-w-0 flex-1 select-none ${
              disabled ? 'cursor-not-allowed' : 'cursor-pointer'
            }`}
          >
            <input
              ref={ref}
              id={id}
              name={name}
              type="radio"
              value={value}
              checked={checked}
              onChange={onChange}
              disabled={disabled}
              className="h-4 w-4 border-slate-300 dark:border-slate-700 text-teal-600 focus:ring-teal-500 focus:ring-offset-0 shrink-0"
              {...rest}
            />
            {label && (
              <span className="text-xs sm:text-sm font-semibold text-slate-900 dark:text-slate-100 leading-snug">
                {label}
              </span>
            )}
          </label>
          {helpContent && (
            <Tooltip content={helpContent} position="top" clickToggle>
              <button
                type="button"
                tabIndex={0}
                aria-label="Field description"
                className="inline-flex items-center justify-center w-4 h-4 text-slate-400 hover:text-teal-600 dark:hover:text-teal-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-500 rounded-full cursor-pointer shrink-0 transition-colors"
              >
                <Info className="w-3.5 h-3.5" />
              </button>
            </Tooltip>
          )}
        </div>
      );
    }

    return (
      <div className={`inline-flex items-center gap-1.5 ${className}`}>
        <label
          htmlFor={id}
          className={`inline-flex items-center gap-2 select-none ${
            disabled ? 'opacity-50 cursor-not-allowed' : 'cursor-pointer'
          }`}
        >
          <input
            ref={ref}
            id={id}
            name={name}
            type="radio"
            value={value}
            checked={checked}
            onChange={onChange}
            disabled={disabled}
            className="h-4 w-4 border-slate-300 dark:border-slate-700 text-teal-600 focus:ring-teal-500 focus:ring-offset-0 shrink-0"
            {...rest}
          />
          {label && (
            <span className="text-xs sm:text-sm font-medium text-slate-800 dark:text-slate-200 leading-snug">
              {label}
            </span>
          )}
        </label>
        {helpContent && (
          <Tooltip content={helpContent} position="top" clickToggle>
            <button
              type="button"
              tabIndex={0}
              aria-label="Field description"
              className="inline-flex items-center justify-center w-4 h-4 text-slate-400 hover:text-teal-600 dark:hover:text-teal-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-500 rounded-full cursor-pointer shrink-0 transition-colors"
            >
              <Info className="w-3.5 h-3.5" />
            </button>
          </Tooltip>
        )}
      </div>
    );
  },
);

Radio.displayName = 'Radio';
export default Radio;
