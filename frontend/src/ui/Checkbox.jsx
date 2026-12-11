import React from 'react';
import { Info } from 'lucide-react';
import Tooltip from './Tooltip';

/**
 * Checkbox Component
 * Accessible styled checkbox with optional title, description text, and info tooltip icon.
 */
const Checkbox = React.forwardRef(
  ({ id, label, description, tooltip, checked, onChange, disabled = false, className = '', ...rest }, ref) => {
    const generatedId = React.useId();
    const inputId = id || generatedId;
    return (
      <div className={`inline-flex items-start gap-2 ${className}`}>
        <label
          htmlFor={inputId}
          className={`inline-flex items-start gap-2.5 select-none ${
            disabled ? 'opacity-50 cursor-not-allowed' : 'cursor-pointer'
          }`}
        >
          <input
            ref={ref}
            id={inputId}
            type="checkbox"
            checked={checked}
            onChange={onChange}
            disabled={disabled}
            className="mt-0.5 h-4 w-4 rounded border-slate-300 dark:border-slate-700 text-teal-600 focus:ring-teal-500 focus:ring-offset-0 transition-colors"
            {...rest}
          />
          {(label || description) && (
            <div className="flex flex-col">
              {label && (
                <span className="text-xs sm:text-sm font-medium text-slate-800 dark:text-slate-200">
                  {label}
                </span>
              )}
              {description && (
                <span className="text-[11px] sm:text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                  {description}
                </span>
              )}
            </div>
          )}
        </label>
        {tooltip && (
          <Tooltip content={tooltip} position="top">
            <button
              type="button"
              tabIndex={0}
              onClick={(e) => {
                e.preventDefault();
                e.stopPropagation();
              }}
              aria-label="Field description"
              className="mt-0.5 inline-flex items-center justify-center text-slate-400 hover:text-teal-600 dark:hover:text-teal-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-500 rounded-full cursor-help shrink-0"
            >
              <Info className="w-3.5 h-3.5" />
            </button>
          </Tooltip>
        )}
      </div>
    );
  },
);

Checkbox.displayName = 'Checkbox';
export default Checkbox;
