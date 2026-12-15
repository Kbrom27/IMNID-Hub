import React from 'react';
import FieldLabel from './FieldLabel';

/**
 * FormField Component
 * Standard wrapper providing concise label, (i) description icon, required indicator, and error messaging.
 */
const FormField = ({
  label,
  id,
  required = false,
  hint,
  tooltip,
  description,
  error,
  cornerAction,
  children,
  className = '',
}) => {
  return (
    <div className={`space-y-1.5 ${className}`}>
      {(label || cornerAction) && (
        <div className="flex items-center justify-between gap-2 min-h-[20px]">
          {label ? (
            <FieldLabel
              htmlFor={id}
              label={label}
              required={required}
              tooltip={tooltip || description || hint}
            />
          ) : (
            <span />
          )}
          {cornerAction && <div className="text-xs shrink-0">{cornerAction}</div>}
        </div>
      )}

      {children}

      {error ? (
        <p className="text-xs font-medium text-rose-600 dark:text-rose-400 flex items-center gap-1 mt-1" role="alert">
          {error}
        </p>
      ) : null}
    </div>
  );
};

export default FormField;
