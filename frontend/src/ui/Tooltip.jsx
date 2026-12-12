import React, { useState, useRef, useEffect, useId, useCallback } from 'react';
import { createPortal } from 'react-dom';

/**
 * Tooltip Component
 * Accessible portal hover/focus tooltip with viewport boundary clamping so
 * tooltips never clip inside overflow-hidden cards or scrolling tables.
 * Props:
 * @param {string | React.ReactNode} content - Tooltip message
 * @param {'top' | 'bottom' | 'left' | 'right'} position (default: 'top')
 * @param {React.ReactNode} children - Trigger element
 * @param {string} className
 */
const Tooltip = ({ content, position = 'top', children, className = '' }) => {
  const [visible, setVisible] = useState(false);
  const [coords, setCoords] = useState(null);
  const triggerRef = useRef(null);
  const tooltipId = useId();

  const updateCoords = useCallback(() => {
    const el = triggerRef.current;
    if (!el || typeof window === 'undefined') return;
    const rect = el.getBoundingClientRect();
    // JSDOM or hidden element with zero dimensions falls back gracefully
    if (rect.width === 0 && rect.height === 0) {
      setCoords(null);
      return;
    }
    const margin = 8;
    const vw = window.innerWidth || 1024;
    const vh = window.innerHeight || 768;

    let top = rect.top - margin;
    let left = rect.left + rect.width / 2;
    let resolvedPos = position;

    if (position === 'top' && rect.top < 72) resolvedPos = 'bottom';
    if (position === 'bottom' && vh - rect.bottom < 72) resolvedPos = 'top';

    if (resolvedPos === 'top') {
      top = rect.top - margin;
      left = Math.min(vw - 140, Math.max(140, rect.left + rect.width / 2));
    } else if (resolvedPos === 'bottom') {
      top = rect.bottom + margin;
      left = Math.min(vw - 140, Math.max(140, rect.left + rect.width / 2));
    } else if (resolvedPos === 'left') {
      top = rect.top + rect.height / 2;
      left = Math.max(16, rect.left - margin);
    } else if (resolvedPos === 'right') {
      top = rect.top + rect.height / 2;
      left = Math.min(vw - 16, rect.right + margin);
    }

    setCoords({ top, left, pos: resolvedPos });
  }, [position]);

  useEffect(() => {
    if (!visible) return undefined;
    updateCoords();
    window.addEventListener('scroll', updateCoords, true);
    window.addEventListener('resize', updateCoords);
    return () => {
      window.removeEventListener('scroll', updateCoords, true);
      window.removeEventListener('resize', updateCoords);
    };
  }, [visible, updateCoords]);

  if (!content) return children;

  const fallbackPositions = {
    top: 'bottom-full left-1/2 -translate-x-1/2 mb-1.5',
    bottom: 'top-full left-1/2 -translate-x-1/2 mt-1.5',
    left: 'right-full top-1/2 -translate-y-1/2 mr-1.5',
    right: 'left-full top-1/2 -translate-y-1/2 ml-1.5',
  };

  const portalTransforms = {
    top: '-translate-x-1/2 -translate-y-full',
    bottom: '-translate-x-1/2',
    left: '-translate-x-full -translate-y-1/2',
    right: '-translate-y-1/2',
  };

  const tooltipBubble =
    visible && coords && typeof document !== 'undefined'
      ? createPortal(
          <div
            id={tooltipId}
            role="tooltip"
            style={{ top: `${coords.top}px`, left: `${coords.left}px` }}
            className={`fixed z-[90] px-2.5 py-1.5 text-xs font-normal leading-relaxed text-left text-white bg-slate-900 dark:bg-slate-800 border border-slate-700/80 rounded-lg shadow-xl w-max max-w-[260px] whitespace-normal pointer-events-none transition-opacity animate-in fade-in duration-100 ${
              portalTransforms[coords.pos] || portalTransforms.top
            }`}
          >
            {content}
          </div>,
          document.body
        )
      : visible && (
          <div
            id={tooltipId}
            role="tooltip"
            className={`absolute z-[90] px-2.5 py-1.5 text-xs font-normal leading-relaxed text-left text-white bg-slate-900 dark:bg-slate-800 border border-slate-700/80 rounded-lg shadow-xl w-max max-w-[260px] whitespace-normal pointer-events-none transition-opacity animate-in fade-in duration-100 ${
              fallbackPositions[position] || fallbackPositions.top
            }`}
          >
            {content}
          </div>
        );

  return (
    <div
      ref={triggerRef}
      className={`relative inline-flex ${className}`}
      aria-describedby={visible ? tooltipId : undefined}
      onMouseEnter={() => setVisible(true)}
      onMouseLeave={() => setVisible(false)}
      onFocus={() => setVisible(true)}
      onBlur={() => setVisible(false)}
    >
      {children}
      {!coords && tooltipBubble}
      {coords && tooltipBubble}
    </div>
  );
};

export default Tooltip;
