import React from 'react';
import { Info } from 'lucide-react';
import Tooltip from './Tooltip';

/**
 * Switch Component
 * Accessible toggle switch with concise label and click/hover (i) description icon.
 */
const Switch = React.forwardRef(
  ({ id, label, description, tooltip, hint, helperText, checked, onChange, disabled = false, className = '', ...rest }, ref) => {
    const helpContent = tooltip || description || helperText || hint;

    return (
      <div className={`inline-flex items-center justify-between gap-3 ${className}`}>
        {(label || helpContent) && (
          <div className="inline-flex items-center gap-1.5 min-w-0">
            {label && (
              <label
                htmlFor={id}
                className={`text-xs sm:text-sm font-medium text-slate-800 dark:text-slate-200 leading-snug select-none ${
                  disabled ? 'opacity-50 cursor-not-allowed' : 'cursor-pointer'
                }`}
              >
                {label}
              </label>
            )}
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
        )}

        <button
          ref={ref}
          id={id}
          type="button"
          role="switch"
          aria-checked={checked}
          disabled={disabled}
          onClick={() => !disabled && onChange && onChange(!checked)}
          className={`relative inline-flex h-5 w-9 flex-shrink-0 rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-500 ${
            disabled ? 'opacity-50 cursor-not-allowed' : 'cursor-pointer'
          } ${checked ? 'bg-teal-600' : 'bg-slate-300 dark:bg-slate-700'}`}
          {...rest}
        >
          <span
            aria-hidden="true"
            className={`pointer-events-none inline-block h-4 w-4 transform rounded-full bg-white shadow-xs ring-0 transition duration-200 ease-in-out ${
              checked ? 'translate-x-4' : 'translate-x-0'
            }`}
          />
        </button>
      </div>
    );
  },
);

Switch.displayName = 'Switch';
export default Switch;
