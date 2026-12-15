import React from 'react';
import Spinner from './Spinner';

/**
 * Button Component
 * Props:
 * @param {'primary' | 'secondary' | 'outline' | 'ghost' | 'warning' | 'danger' | 'success'} variant - Visual style variant (default: 'primary')
 * @param {'sm' | 'md' | 'lg'} size - Sizing scale (default: 'md')
 * @param {boolean} loading - Displays inline spinner and disables button (default: false)
 * @param {React.ReactNode} icon - Optional icon node placed before text
 * @param {React.ReactNode} children - Button label or contents
 * @param {boolean} disabled - Disabled state
 * @param {string} className - Additional CSS class names
 * @param {React.ButtonHTMLAttributes} ...rest - HTML button attributes
 */
const Button = React.forwardRef(
  (
    {
      variant = 'primary',
      size = 'md',
      loading = false,
      icon,
      children,
      disabled,
      className = '',
      type = 'button',
      ...rest
    },
    ref,
  ) => {
    const baseStyles =
      'inline-flex items-center justify-center font-semibold transition-all duration-150 select-none cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-1 dark:focus-visible:ring-offset-slate-950 disabled:opacity-50 disabled:cursor-not-allowed disabled:pointer-events-none active:scale-[0.98]';

    const sizes = {
      sm: 'px-3 py-1.5 text-xs gap-1.5 min-h-[34px] rounded-lg',
      md: 'px-4 py-2.5 text-sm gap-2 min-h-[42px] rounded-xl',
      lg: 'px-6 py-3 text-base font-bold gap-2.5 min-h-[48px] rounded-xl',
    };

    const variants = {
      primary:
        'bg-gradient-to-b from-teal-500 to-teal-600 hover:from-teal-500 hover:to-teal-700 active:from-teal-700 active:to-teal-800 text-white shadow-[0_1px_2px_rgba(15,23,42,0.08),0_6px_16px_-4px_rgba(13,148,136,0.42),inset_0_1px_0_rgba(255,255,255,0.22)] hover:shadow-[0_8px_20px_-4px_rgba(13,148,136,0.5),inset_0_1px_0_rgba(255,255,255,0.28)] focus-visible:ring-teal-500 border border-teal-700/20 dark:border-teal-400/20',
      secondary:
        'bg-white hover:bg-slate-50/90 active:bg-slate-100 text-slate-800 border border-slate-200/90 hover:border-slate-300 shadow-[0_1px_2px_rgba(15,23,42,0.04)] hover:shadow-sm focus-visible:ring-slate-400 dark:bg-slate-800/90 dark:text-slate-100 dark:border-slate-700/80 dark:hover:bg-slate-800 dark:hover:border-slate-600',
      outline:
        'bg-transparent hover:bg-slate-100/80 active:bg-slate-200/70 text-slate-700 border border-slate-200/90 hover:border-slate-300 focus-visible:ring-teal-500 dark:text-slate-200 dark:border-slate-700 dark:hover:bg-slate-800/80',
      ghost:
        'bg-transparent hover:bg-slate-100/90 active:bg-slate-200/80 text-slate-700 focus-visible:ring-slate-400 dark:text-slate-300 dark:hover:bg-slate-800/80',
      warning:
        'bg-gradient-to-b from-amber-500 to-amber-600 hover:from-amber-500 hover:to-amber-700 text-white shadow-[0_6px_16px_-4px_rgba(217,119,6,0.38),inset_0_1px_0_rgba(255,255,255,0.22)] focus-visible:ring-amber-500 border border-amber-700/20 dark:from-amber-400 dark:to-amber-500 dark:text-slate-950',
      success:
        'bg-gradient-to-b from-emerald-500 to-emerald-600 hover:from-emerald-500 hover:to-emerald-700 text-white shadow-[0_6px_16px_-4px_rgba(5,150,105,0.38),inset_0_1px_0_rgba(255,255,255,0.22)] focus-visible:ring-emerald-500 border border-emerald-700/20',
      danger:
        'bg-gradient-to-b from-rose-500 to-rose-600 hover:from-rose-500 hover:to-rose-700 text-white shadow-[0_6px_16px_-4px_rgba(225,29,72,0.38),inset_0_1px_0_rgba(255,255,255,0.22)] focus-visible:ring-rose-500 border border-rose-700/20',
    };

    const spinnerColor =
      variant === 'secondary' || variant === 'outline' || variant === 'ghost' ? 'teal' : 'white';

    return (
      <button
        ref={ref}
        type={type}
        disabled={disabled || loading}
        className={`${baseStyles} ${sizes[size] || sizes.md} ${variants[variant] || variants.primary} ${className}`}
        {...rest}
      >
        {loading ? (
          <Spinner size={size === 'sm' ? 'xs' : 'sm'} color={spinnerColor} className="flex-shrink-0" />
        ) : (
          icon && <span className="flex-shrink-0 flex items-center">{icon}</span>
        )}
        {children !== undefined && children !== null && children !== '' && (
          <span className="truncate">{children}</span>
        )}
      </button>
    );
  },
);

Button.displayName = 'Button';
export default Button;
