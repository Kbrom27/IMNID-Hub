import React from 'react';
import { Info } from 'lucide-react';
import Tooltip from './Tooltip';

/**
 * FieldLabel Component
 * Renders a concise field label with an optional "(i)" info icon popover
 * (click to toggle/pin, or hover/focus to preview) explaining the field in plain language.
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
    <div className="inline-flex items-center gap-1.5 min-h-[20px]">
      <label htmlFor={htmlFor} className={`inline-flex items-center gap-1.5 leading-snug ${className}`}>
        {leadingIcon}
        <span>
          {label}
          {required && <span className="text-rose-500 ml-1" aria-hidden="true">*</span>}
        </span>
      </label>
      {helpContent && (
        <Tooltip content={helpContent} position="top" clickToggle>
          <button
            type="button"
            tabIndex={0}
            className="inline-flex items-center justify-center w-4 h-4 text-slate-400 hover:text-teal-600 dark:hover:text-teal-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-500 rounded-full cursor-pointer shrink-0 transition-colors"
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
