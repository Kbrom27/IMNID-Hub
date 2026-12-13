import React, { createContext, useContext, useState, useCallback, useRef, useEffect } from 'react';
import { CheckCircle2, AlertCircle, AlertTriangle, Info, X } from 'lucide-react';

const ToastContext = createContext(null);

function formatToastMessage(val) {
  if (val === null || val === undefined) return '';
  if (typeof val === 'string') {
    return val === '[object Object]' ? 'An unexpected error occurred. Please verify your inputs.' : val;
  }
  if (val instanceof Error) {
    const msg = val.message;
    return msg === '[object Object]' ? 'An unexpected error occurred. Please verify your inputs.' : msg;
  }
  if (Array.isArray(val)) {
    return val
      .map((item) => {
        if (typeof item === 'string') return item;
        if (item && item.msg) return item.loc ? `${item.loc.join('.')}: ${item.msg}` : item.msg;
        return JSON.stringify(item);
      })
      .join('; ');
  }
  if (typeof val === 'object') {
    if (val.message !== undefined && val.message !== null) return formatToastMessage(val.message);
    if (val.detail !== undefined && val.detail !== null) return formatToastMessage(val.detail);
    if (val.error !== undefined && val.error !== null) return formatToastMessage(val.error);
    if (val.msg !== undefined && val.msg !== null) return formatToastMessage(val.msg);
    try {
      return JSON.stringify(val);
    } catch {
      return 'An unexpected error occurred.';
    }
  }
  return String(val);
}

/**
 * ToastProvider & useToast
 * Non-blocking stacked notifications anchored top-right (clear of bottom-right ActiveJobsTray)
 * with pause-on-hover timers, bounded queue (max 4), and optional action button.
 */
export const ToastProvider = ({ children }) => {
  const [toasts, setToasts] = useState([]);
  const timersRef = useRef(new Map());

  const clearToastTimer = useCallback((id) => {
    const entry = timersRef.current.get(id);
    if (entry?.timer) {
      clearTimeout(entry.timer);
      timersRef.current.delete(id);
    }
  }, []);

  const removeToast = useCallback(
    (id) => {
      clearToastTimer(id);
      setToasts((prev) => prev.filter((t) => t.id !== id));
    },
    [clearToastTimer]
  );

  const startTimer = useCallback(
    (id, remainingMs) => {
      if (!remainingMs || remainingMs <= 0) return;
      clearToastTimer(id);
      const startedAt = Date.now();
      const timer = setTimeout(() => {
        removeToast(id);
      }, remainingMs);
      timersRef.current.set(id, { timer, remainingMs, startedAt });
    },
    [clearToastTimer, removeToast]
  );

  const pauseTimer = useCallback(
    (id) => {
      const entry = timersRef.current.get(id);
      if (!entry) return;
      clearTimeout(entry.timer);
      const elapsed = Date.now() - entry.startedAt;
      const nextRemaining = Math.max(400, entry.remainingMs - elapsed);
      timersRef.current.set(id, { timer: null, remainingMs: nextRemaining, startedAt: 0 });
    },
    []
  );

  const resumeTimer = useCallback(
    (id) => {
      const entry = timersRef.current.get(id);
      if (!entry || entry.timer) return;
      startTimer(id, entry.remainingMs);
    },
    [startTimer]
  );

  useEffect(() => {
    const refMap = timersRef.current;
    return () => {
      refMap.forEach((entry) => entry?.timer && clearTimeout(entry.timer));
      refMap.clear();
    };
  }, []);

  const addToast = useCallback(
    (toast) => {
      const id = Math.random().toString(36).substring(2, 9);
      const duration = toast.duration !== undefined ? toast.duration : 4500;
      const newToast = {
        id,
        variant: toast.variant || 'info',
        title: toast.title || null,
        message: toast.message || '',
        action: toast.action || null,
        duration,
      };

      setToasts((prev) => [...prev.slice(-3), newToast]);
      if (duration > 0) {
        startTimer(id, duration);
      }
      return id;
    },
    [startTimer]
  );

  const showToast = (messageOrObj, variant = 'info', title = null, action = null) => {
    if (
      messageOrObj &&
      typeof messageOrObj === 'object' &&
      !(messageOrObj instanceof Error) &&
      (messageOrObj.variant || messageOrObj.title || messageOrObj.action)
    ) {
      const v = messageOrObj.variant === 'error' ? 'danger' : messageOrObj.variant || 'info';
      const msg = formatToastMessage(
        messageOrObj.message ?? messageOrObj.detail ?? messageOrObj.error ?? messageOrObj
      );
      return addToast({ ...messageOrObj, message: msg, variant: v });
    }
    const v = variant === 'error' ? 'danger' : variant;
    const msg = formatToastMessage(messageOrObj);
    return addToast({ variant: v, message: msg, title, action });
  };

  const toast = {
    show: addToast,
    showToast,
    success: (message, title, action) => addToast({ variant: 'success', message, title, action }),
    error: (message, title, action) =>
      addToast({ variant: 'danger', message, title, action, duration: 6000 }),
    warning: (message, title, action) => addToast({ variant: 'warning', message, title, action }),
    info: (message, title, action) => addToast({ variant: 'info', message, title, action }),
    dismiss: removeToast,
  };

  const icons = {
    success: (
      <div className="w-8 h-8 rounded-xl bg-emerald-50 dark:bg-emerald-950/60 border border-emerald-200/80 dark:border-emerald-800/70 flex items-center justify-center shrink-0">
        <CheckCircle2 className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
      </div>
    ),
    danger: (
      <div className="w-8 h-8 rounded-xl bg-rose-50 dark:bg-rose-950/60 border border-rose-200/80 dark:border-rose-800/70 flex items-center justify-center shrink-0">
        <AlertCircle className="w-4 h-4 text-rose-600 dark:text-rose-400" />
      </div>
    ),
    warning: (
      <div className="w-8 h-8 rounded-xl bg-amber-50 dark:bg-amber-950/60 border border-amber-200/80 dark:border-amber-800/70 flex items-center justify-center shrink-0">
        <AlertTriangle className="w-4 h-4 text-amber-600 dark:text-amber-400" />
      </div>
    ),
    info: (
      <div className="w-8 h-8 rounded-xl bg-sky-50 dark:bg-sky-950/60 border border-sky-200/80 dark:border-sky-800/70 flex items-center justify-center shrink-0">
        <Info className="w-4 h-4 text-sky-600 dark:text-sky-400" />
      </div>
    ),
  };

  const borders = {
    success: 'border-slate-200/90 dark:border-slate-800 border-l-4 border-l-emerald-500 dark:border-l-emerald-400 bg-white/95 dark:bg-[#0e1525]/95',
    danger: 'border-slate-200/90 dark:border-slate-800 border-l-4 border-l-rose-500 dark:border-l-rose-400 bg-white/95 dark:bg-[#0e1525]/95',
    warning: 'border-slate-200/90 dark:border-slate-800 border-l-4 border-l-amber-500 dark:border-l-amber-400 bg-white/95 dark:bg-[#0e1525]/95',
    info: 'border-slate-200/90 dark:border-slate-800 border-l-4 border-l-sky-500 dark:border-l-sky-400 bg-white/95 dark:bg-[#0e1525]/95',
  };

  return (
    <ToastContext.Provider value={toast}>
      {children}
      {/* Top-right stacked Toast viewport (never collides with bottom-right ActiveJobsTray) */}
      <div
        aria-live="polite"
        className="fixed top-20 right-4 z-50 flex flex-col gap-2.5 max-w-sm w-full pointer-events-none px-3 sm:px-0"
      >
        {toasts.map((t) => (
          <div
            key={t.id}
            role="status"
            onMouseEnter={() => pauseTimer(t.id)}
            onMouseLeave={() => resumeTimer(t.id)}
            className={`pointer-events-auto flex items-start gap-3 p-3.5 rounded-2xl border backdrop-blur-md shadow-dropdown transition-all animate-in fade-in slide-in-from-top-1 duration-150 ${
              borders[t.variant] || borders.info
            }`}
          >
            {icons[t.variant] || icons.info}
            <div className="flex-1 min-w-0">
              {t.title && (
                <h4 className="text-xs font-bold text-slate-900 dark:text-slate-100 mb-0.5">
                  {t.title}
                </h4>
              )}
              <p className="text-xs text-slate-600 dark:text-slate-300 leading-relaxed break-words">
                {t.message}
              </p>
              {t.action?.label && typeof t.action.onClick === 'function' && (
                <button
                  type="button"
                  onClick={() => {
                    t.action.onClick();
                    removeToast(t.id);
                  }}
                  className="mt-1.5 text-[11px] font-bold text-teal-600 dark:text-teal-400 hover:underline cursor-pointer"
                >
                  {t.action.label}
                </button>
              )}
            </div>
            <button
              type="button"
              onClick={() => removeToast(t.id)}
              aria-label="Dismiss notification"
              className="p-1 rounded text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 transition-colors cursor-pointer"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
};

export const useToast = () => {
  const ctx = useContext(ToastContext);
  if (!ctx) {
    return {
      show: () => {},
      showToast: () => {},
      success: () => {},
      error: () => {},
      warning: () => {},
      info: () => {},
      dismiss: () => {},
    };
  }
  return ctx;
};

export default ToastProvider;
