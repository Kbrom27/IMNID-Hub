import React from 'react';
import { Info } from 'lucide-react';
import Tooltip from './Tooltip';

/**
 * FieldLabel Component
 * Renders a concise field label with an optional "(i)" info icon tooltip
 * that explains the field in plain non-technical language.
 */
const FieldLabel = ({
  htmlFor,
  label,
  required = false,
  tooltip,
  description,
  hint,
  helperText,
  leadingIcon,
  className = 'block text-sm font-bold text-slate-800 dark:text-slate-200 select-none',
}) => {
  const helpContent = tooltip || description || helperText || hint;
  if (!label) return null;

  return (
    <div className="inline-flex items-center gap-1.5 flex-wrap">
      <label htmlFor={htmlFor} className={`inline-flex items-center gap-1.5 ${className}`}>
        {leadingIcon}
        <span>
          {label}
          {required && <span className="text-rose-500 ml-1" aria-hidden="true">*</span>}
        </span>
      </label>
      {helpContent && (
        <Tooltip content={helpContent} position="top">
          <button
            type="button"
            tabIndex={0}
            onClick={(e) => {
              e.preventDefault();
              e.stopPropagation();
            }}
            className="inline-flex items-center justify-center text-slate-400 hover:text-teal-600 dark:hover:text-teal-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-500 rounded-full cursor-help shrink-0"
            aria-label="Field description"
          >
            <Info className="w-3.5 h-3.5" />
          </button>
        </Tooltip>
      )}
    </div>
  );
};

export default FieldLabel;
