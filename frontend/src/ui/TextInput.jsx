import React, { useState } from 'react';
import { Eye, EyeOff } from 'lucide-react';
import FieldLabel from './FieldLabel';

/**
 * TextInput Component
 * Accessible input with bold label support, optional description tooltip icon,
 * automatic Show/Hide toggle for password inputs, prefix/suffix icons, mono support, and validation state.
 */
const TextInput = React.forwardRef(
  (
    {
      id,
      label,
      required = false,
      hint,
      helperText,
      tooltip,
      description,
      type = 'text',
      leadingIcon,
      trailingIcon,
      hidePasswordToggle = false,
      error = false,
      mono = false,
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
    const isPassword = type === 'password' && !hidePasswordToggle;
    const [showPassword, setShowPassword] = useState(false);

    const effectiveType = isPassword ? (showPassword ? 'text' : 'password') : type;
    const effectiveTrailing =
      trailingIcon ||
      (isPassword ? (
        <button
          type="button"
          onClick={() => setShowPassword((prev) => !prev)}
          disabled={disabled}
          aria-label={showPassword ? 'Hide password' : 'Show password'}
          title={showPassword ? 'Hide password' : 'Show password'}
          className="p-1 rounded-md text-slate-400 hover:text-slate-600 dark:text-slate-500 dark:hover:text-slate-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-500 transition-colors cursor-pointer"
        >
          {showPassword ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
        </button>
      ) : null);

    const inputElement = (
      <div className={`relative flex items-center w-full ${containerClassName}`}>
        {leadingIcon && (
          <div className="absolute left-3.5 flex items-center pointer-events-none text-slate-400 dark:text-slate-500">
            {leadingIcon}
          </div>
        )}
        <input
          ref={ref}
          id={inputId}
          type={effectiveType}
          disabled={disabled}
          className={`w-full h-[42px] rounded-xl border text-sm font-medium transition-all duration-150 py-2.5 bg-white dark:bg-slate-900/90 text-slate-900 dark:text-slate-100 placeholder:text-slate-400 dark:placeholder:text-slate-500 shadow-[0_1px_2px_rgba(15,23,42,0.03)] focus:outline-none focus:ring-4 disabled:opacity-50 disabled:bg-slate-50 dark:disabled:bg-slate-800 disabled:cursor-not-allowed ${
            leadingIcon ? 'pl-10' : 'pl-3.5'
          } ${effectiveTrailing ? 'pr-10' : 'pr-3.5'} ${
            hasError
              ? 'border-rose-400 dark:border-rose-500 focus:border-rose-500 focus:ring-rose-500/15'
              : 'border-slate-200/90 dark:border-slate-700/90 hover:border-slate-300 dark:hover:border-slate-600 focus:border-teal-500 dark:focus:border-teal-400 focus:ring-teal-500/15 dark:focus:ring-teal-400/20'
          } ${mono ? 'font-mono text-xs' : ''} ${className}`}
          {...rest}
        />
        {effectiveTrailing && (
          <div className="absolute right-2.5 flex items-center text-slate-400 dark:text-slate-500">
            {effectiveTrailing}
          </div>
        )}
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

TextInput.displayName = 'TextInput';
export default TextInput;
