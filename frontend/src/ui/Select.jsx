import React from 'react';
import { ChevronDown } from 'lucide-react';
import FieldLabel from './FieldLabel';

/**
 * Select Component
 * Styled native select element with custom arrow, optional info tooltip icon, and consistent focus styling.
 */
const Select = React.forwardRef(
  (
    {
      id,
      label,
      required = false,
      hint,
      helperText,
      tooltip,
      description,
      options,
      error = false,
      disabled = false,
      children,
      className = '',
      containerClassName = '',
      ...rest
    },
    ref,
  ) => {
    const generatedId = React.useId();
    const selectId = id || (label ? generatedId : undefined);
    const hasError = Boolean(error);
    const errorMessage = typeof error === 'string' ? error : null;

    const selectElement = (
      <div className={`relative flex items-center w-full ${containerClassName}`}>
        <select
          ref={ref}
          id={selectId}
          disabled={disabled}
          className={`w-full h-[42px] appearance-none rounded-xl border text-sm font-medium transition-all duration-150 py-2.5 pl-3.5 pr-10 bg-white dark:bg-slate-900/90 text-slate-900 dark:text-slate-100 shadow-[0_1px_2px_rgba(15,23,42,0.03)] focus:outline-none focus:ring-4 disabled:opacity-50 disabled:bg-slate-50 dark:disabled:bg-slate-800 disabled:cursor-not-allowed ${
            hasError
              ? 'border-rose-400 dark:border-rose-500 focus:border-rose-500 focus:ring-rose-500/15'
              : 'border-slate-200/90 dark:border-slate-700/90 hover:border-slate-300 dark:hover:border-slate-600 focus:border-teal-500 dark:focus:border-teal-400 focus:ring-teal-500/15 dark:focus:ring-teal-400/20'
          } ${className}`}
          {...rest}
        >
          {Array.isArray(options)
            ? options.map((opt) => (
                <option key={opt.value} value={opt.value} disabled={opt.disabled}>
                  {opt.label}
                </option>
              ))
            : children}
        </select>
        <div className="absolute right-3 pointer-events-none text-slate-400 dark:text-slate-500">
          <ChevronDown className="w-4 h-4" />
        </div>
      </div>
    );

    if (label) {
      return (
        <div className="w-full space-y-1.5">
          <FieldLabel
            htmlFor={selectId}
            label={label}
            required={required}
            tooltip={tooltip}
            description={description}
            helperText={helperText}
            hint={hint}
          />
          {selectElement}
          {errorMessage && (
            <p className="text-xs font-semibold text-rose-600 dark:text-rose-400 mt-1">{errorMessage}</p>
          )}
        </div>
      );
    }

    return selectElement;
  },
);

Select.displayName = 'Select';
export default Select;
