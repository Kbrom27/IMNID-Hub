import React from 'react';

/**
 * Card Component
 * Luminous modern container with rounded-2xl corners, soft ambient elevation,
 * and subtle dark-mode specular top edge.
 */
export const Card = ({ children, className = '', ...rest }) => (
  <div
    className={`bg-white dark:bg-[#0e1525] border border-slate-200/80 dark:border-slate-800/90 rounded-2xl shadow-card dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.04),0_8px_24px_-8px_rgba(0,0,0,0.5)] transition-all duration-200 ${className}`}
    {...rest}
  >
    {children}
  </div>
);

export const CardHeader = ({ children, className = '', ...rest }) => (
  <div
    className={`px-5 py-4 sm:px-6 sm:py-5 border-b border-slate-100/90 dark:border-slate-800/80 flex flex-col gap-1 ${className}`}
    {...rest}
  >
    {children}
  </div>
);

export const CardTitle = ({ children, className = '', ...rest }) => (
  <h3
    className={`text-base sm:text-[17px] font-bold tracking-tight text-slate-900 dark:text-white flex items-center gap-2 ${className}`}
    {...rest}
  >
    {children}
  </h3>
);

export const CardDescription = ({ children, className = '', ...rest }) => {
  if (!children) return null;
  return (
    <p className={`text-xs sm:text-sm text-slate-500 dark:text-slate-400 mt-0.5 leading-relaxed ${className}`} {...rest}>
      {children}
    </p>
  );
};

export const CardContent = ({ children, className = '', ...rest }) => (
  <div className={`p-5 sm:p-6 ${className}`} {...rest}>
    {children}
  </div>
);

export const CardFooter = ({ children, className = '', ...rest }) => (
  <div
    className={`px-5 py-4 sm:px-6 bg-slate-50/70 dark:bg-slate-900/40 border-t border-slate-100 dark:border-slate-800/80 rounded-b-2xl flex items-center justify-between gap-3 ${className}`}
    {...rest}
  >
    {children}
  </div>
);

export default Card;
