import React, { useState, useRef, useEffect, useId, useCallback } from 'react';
import { createPortal } from 'react-dom';

/**
 * Tooltip Component
 * Accessible portal tooltip supporting hover, keyboard focus, and optional click-to-toggle
 * pinning with viewport boundary clamping so descriptions never clip inside overflow-hidden cards.
 */
const Tooltip = ({
  content,
  position = 'top',
  clickToggle = false,
  children,
  className = '',
}) => {
  const [hovered, setHovered] = useState(false);
  const [pinned, setPinned] = useState(false);
  const [coords, setCoords] = useState(null);
  const triggerRef = useRef(null);
  const bubbleRef = useRef(null);
  const tooltipId = useId();

  const visible = hovered || pinned;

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

    if (position === 'top' && rect.top < 88) resolvedPos = 'bottom';
    if (position === 'bottom' && vh - rect.bottom < 88) resolvedPos = 'top';

    if (resolvedPos === 'top') {
      top = rect.top - margin;
      left = Math.min(vw - 150, Math.max(150, rect.left + rect.width / 2));
    } else if (resolvedPos === 'bottom') {
      top = rect.bottom + margin;
      left = Math.min(vw - 150, Math.max(150, rect.left + rect.width / 2));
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

  useEffect(() => {
    if (!pinned) return undefined;
    const handleOutside = (e) => {
      if (
        triggerRef.current &&
        !triggerRef.current.contains(e.target) &&
        (!bubbleRef.current || !bubbleRef.current.contains(e.target))
      ) {
        setPinned(false);
        setHovered(false);
      }
    };
    const handleKey = (e) => {
      if (e.key === 'Escape') {
        setPinned(false);
        setHovered(false);
      }
    };
    document.addEventListener('mousedown', handleOutside);
    document.addEventListener('keydown', handleKey);
    return () => {
      document.removeEventListener('mousedown', handleOutside);
      document.removeEventListener('keydown', handleKey);
    };
  }, [pinned]);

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

  const bubbleClass = `px-3 py-2 text-xs font-normal leading-relaxed text-left text-white bg-slate-900 dark:bg-slate-800 border border-slate-700/80 rounded-xl shadow-xl w-max max-w-[280px] whitespace-normal transition-opacity animate-in fade-in duration-100 ${
    pinned ? 'pointer-events-auto ring-2 ring-teal-500/40' : 'pointer-events-none'
  }`;

  const tooltipBubble =
    visible && coords && typeof document !== 'undefined'
      ? createPortal(
          <div
            ref={bubbleRef}
            id={tooltipId}
            role="tooltip"
            style={{ top: `${coords.top}px`, left: `${coords.left}px` }}
            className={`fixed z-[95] ${bubbleClass} ${
              portalTransforms[coords.pos] || portalTransforms.top
            }`}
          >
            {content}
          </div>,
          document.body
        )
      : visible && (
          <div
            ref={bubbleRef}
            id={tooltipId}
            role="tooltip"
            className={`absolute z-[95] ${bubbleClass} ${
              fallbackPositions[position] || fallbackPositions.top
            }`}
          >
            {content}
          </div>
        );

  const handleClick = (e) => {
    if (!clickToggle) return;
    e.preventDefault();
    e.stopPropagation();
    setPinned((prev) => {
      const next = !prev;
      if (!next) setHovered(false);
      return next;
    });
  };

  return (
    <div
      ref={triggerRef}
      className={`relative inline-flex items-center ${className}`}
      aria-describedby={visible ? tooltipId : undefined}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      onFocus={() => setHovered(true)}
      onBlur={() => setHovered(false)}
      onClick={clickToggle ? handleClick : undefined}
    >
      {children}
      {!coords && tooltipBubble}
      {coords && tooltipBubble}
    </div>
  );
};

export default Tooltip;
