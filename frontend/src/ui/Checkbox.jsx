import React from 'react';
import { Info } from 'lucide-react';
import Tooltip from './Tooltip';

/**
 * Checkbox Component
 * Accessible styled checkbox with concise label and click/hover (i) description icon.
 */
const Checkbox = React.forwardRef(
  ({ id, label, description, tooltip, hint, helperText, checked, onChange, disabled = false, className = '', ...rest }, ref) => {
    const generatedId = React.useId();
    const inputId = id || generatedId;
    const helpContent = tooltip || description || helperText || hint;

    return (
      <div className={`inline-flex items-center gap-1.5 ${className}`}>
        <label
          htmlFor={inputId}
          className={`inline-flex items-center gap-2 select-none ${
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
            className="h-4 w-4 rounded border-slate-300 dark:border-slate-700 text-teal-600 focus:ring-teal-500 focus:ring-offset-0 transition-colors shrink-0"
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

Checkbox.displayName = 'Checkbox';
export default Checkbox;
