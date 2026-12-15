import React from 'react';
import { Calendar } from 'lucide-react';
import FieldLabel from './FieldLabel';

/**
 * DateInput Component
 * Consistent date picker input with calendar icon, bold label support, optional info tooltip, and validation styling.
 */
const DateInput = React.forwardRef(
  (
    {
      id,
      label,
      required = false,
      hint,
      helperText,
      tooltip,
      description,
      value,
      onChange,
      error = false,
      disabled = false,
      className = '',
      containerClassName = '',
      ...rest
    },
    ref,
  ) => {
    const generatedId = React.useId();
    const inputId = id || (label ? generatedId : undefined);
    const hasError = Boolean(error);
    const errorMessage = typeof error === 'string' ? error : null;

    const inputElement = (
      <div className={`relative flex items-center w-full ${containerClassName}`}>
        <div className="absolute left-3.5 flex items-center pointer-events-none text-slate-400 dark:text-slate-500">
          <Calendar className="w-4 h-4 text-teal-600 dark:text-teal-400" />
        </div>
        <input
          ref={ref}
          id={inputId}
          type="date"
          value={value}
          onChange={onChange}
          disabled={disabled}
          className={`w-full h-[42px] rounded-xl border text-sm font-sans tabular-nums font-medium transition-all duration-150 py-2.5 pl-10 pr-3.5 bg-white dark:bg-slate-900/90 text-slate-900 dark:text-slate-100 placeholder:text-slate-400 shadow-[0_1px_2px_rgba(15,23,42,0.03)] focus:outline-none focus:ring-4 disabled:opacity-50 disabled:bg-slate-50 dark:disabled:bg-slate-800 disabled:cursor-not-allowed ${
            hasError
              ? 'border-rose-400 dark:border-rose-500 focus:border-rose-500 focus:ring-rose-500/15'
              : 'border-slate-200/90 dark:border-slate-700/90 hover:border-slate-300 dark:hover:border-slate-600 focus:border-teal-500 dark:focus:border-teal-400 focus:ring-teal-500/15 dark:focus:ring-teal-400/20'
          } ${className}`}
          {...rest}
        />
      </div>
    );

    if (label) {
      return (
        <div className="w-full space-y-1.5">
          <FieldLabel
            htmlFor={inputId}
            label={label}
            required={required}
            tooltip={tooltip}
            description={description}
            helperText={helperText}
            hint={hint}
          />
          {inputElement}
          {errorMessage && (
            <p className="text-xs font-semibold text-rose-600 dark:text-rose-400 mt-1">{errorMessage}</p>
          )}
        </div>
      );
    }

    return inputElement;
  },
);

DateInput.displayName = 'DateInput';
export default DateInput;
