import React, { useState, useEffect, useRef, useMemo } from 'react';
import { Search, ChevronDown, Check, X } from 'lucide-react';
import { FieldLabel } from '../../ui';

/**
 * SearchableFacilitySelect
 * Shared WAI-ARIA combobox/listbox facility selector (filters by facility name or code,
 * supports ArrowUp/ArrowDown/Enter/Escape keyboard navigation) used across Bahmni & OpenMRS 3.
 */
const SearchableFacilitySelect = ({
  label = 'Target Facility',
  value,
  facilities = [],
  onSelect,
  id = 'searchable-facility-select',
  disabled = false,
  tooltip,
  description,
}) => {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [highlightIdx, setHighlightIdx] = useState(0);
  const containerRef = useRef(null);
  const inputRef = useRef(null);

  const selectedFacility = useMemo(
    () => facilities.find((f) => f.name === value) || null,
    [facilities, value]
  );

  const filteredFacilities = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return facilities;
    return facilities.filter(
      (f) =>
        String(f.name || '').toLowerCase().includes(q) ||
        String(f.code || '').toLowerCase().includes(q)
    );
  }, [facilities, query]);

  useEffect(() => {
    setHighlightIdx(0);
  }, [query, open]);

  useEffect(() => {
    if (!open) return;
    const timer = setTimeout(() => inputRef.current?.focus(), 20);
    const handleClickOutside = (e) => {
      if (containerRef.current && !containerRef.current.contains(e.target)) {
        setOpen(false);
      }
    };
    const handleKeyDown = (e) => {
      if (e.key === 'Escape') {
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    document.addEventListener('keydown', handleKeyDown);
    return () => {
      clearTimeout(timer);
      document.removeEventListener('mousedown', handleClickOutside);
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, [open]);

  const handleInputKeyDown = (e) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setHighlightIdx((prev) => (filteredFacilities.length ? (prev + 1) % filteredFacilities.length : 0));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setHighlightIdx((prev) =>
        filteredFacilities.length ? (prev - 1 + filteredFacilities.length) % filteredFacilities.length : 0
      );
    } else if (e.key === 'Enter' && filteredFacilities[highlightIdx]) {
      e.preventDefault();
      onSelect(filteredFacilities[highlightIdx]);
      setOpen(false);
      setQuery('');
    }
  };

  const listboxId = `${id}-listbox`;

  return (
    <div className="space-y-1.5 relative" ref={containerRef}>
      {label && (
        <FieldLabel
          htmlFor={id}
          label={label}
          tooltip={tooltip || description}
        />
      )}
      <button
        id={id}
        type="button"
        role="combobox"
        disabled={disabled}
        aria-expanded={open}
        aria-haspopup="listbox"
        aria-controls={listboxId}
        onClick={() => !disabled && setOpen((prev) => !prev)}
        className="w-full h-[42px] px-3.5 pr-9 rounded-xl border border-slate-200/90 dark:border-slate-700/90 hover:border-slate-300 dark:hover:border-slate-600 bg-white dark:bg-slate-900/90 text-slate-900 dark:text-slate-100 text-sm font-medium text-left flex items-center justify-between shadow-[0_1px_2px_rgba(15,23,42,0.03)] focus:outline-none focus:ring-4 focus:border-teal-500 focus:ring-teal-500/15 transition-all relative cursor-pointer disabled:opacity-60 disabled:cursor-not-allowed"
      >
        <span className="truncate">
          {selectedFacility
            ? `${selectedFacility.name} (${selectedFacility.code})`
            : value || 'Select a facility...'}
        </span>
        <ChevronDown
          className={`w-4 h-4 text-slate-400 absolute right-3 top-1/2 -translate-y-1/2 transition-transform ${
            open ? 'rotate-180' : ''
          }`}
        />
      </button>

      {open && (
        <div className="absolute left-0 right-0 top-full mt-1.5 bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 rounded-xl shadow-xl z-50 overflow-hidden">
          <div className="p-2 border-b border-slate-100 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-850">
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-2.5 pointer-events-none" />
              <input
                ref={inputRef}
                type="text"
                aria-label="Search facility by name or code"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                onKeyDown={handleInputKeyDown}
                placeholder="Search facility by name or code..."
                className="w-full h-8 pl-8 pr-7 text-xs rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-teal-500"
              />
              {query && (
                <button
                  type="button"
                  onClick={() => setQuery('')}
                  className="absolute right-2 top-2 text-slate-400 hover:text-slate-600 dark:hover:text-slate-200"
                  aria-label="Clear search"
                  title="Clear search"
                >
                  <X className="w-3.5 h-3.5" />
                </button>
              )}
            </div>
          </div>

          <div id={listboxId} role="listbox" className="max-h-60 overflow-y-auto p-1">
            {filteredFacilities.length === 0 ? (
              <div className="px-3 py-4 text-xs text-center text-slate-500 dark:text-slate-400">
                {facilities.length === 0
                  ? 'No facilities available for your account.'
                  : <>No facilities match &ldquo;{query}&rdquo;</>}
              </div>
            ) : (
              filteredFacilities.map((fac, idx) => {
                const isSelected = fac.name === value;
                const isHighlighted = idx === highlightIdx;
                return (
                  <button
                    key={`${fac.name}-${fac.code}`}
                    type="button"
                    role="option"
                    aria-selected={isSelected}
                    onMouseEnter={() => setHighlightIdx(idx)}
                    onClick={() => {
                      onSelect(fac);
                      setOpen(false);
                      setQuery('');
                    }}
                    className={`w-full flex items-center justify-between px-2.5 py-2 rounded-lg text-xs text-left transition-colors cursor-pointer ${
                      isSelected
                        ? 'bg-teal-50 dark:bg-teal-950/50 text-teal-800 dark:text-teal-200 font-semibold'
                        : isHighlighted
                        ? 'bg-slate-100 dark:bg-slate-800 text-slate-900 dark:text-slate-100'
                        : 'text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800'
                    }`}
                  >
                    <span className="truncate">
                      {fac.name}{' '}
                      <span className="text-slate-400 dark:text-slate-500 font-mono">
                        ({fac.code})
                      </span>
                    </span>
                    {isSelected && <Check className="w-3.5 h-3.5 text-teal-600 shrink-0 ml-2" />}
                  </button>
                );
              })
            )}
          </div>
        </div>
      )}
    </div>
  );
};

export default SearchableFacilitySelect;
