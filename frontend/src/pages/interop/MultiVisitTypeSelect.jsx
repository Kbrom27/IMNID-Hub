import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Check, ChevronDown, Search, X, AlertTriangle } from 'lucide-react';
import { classifyVisitTypesProgram } from './NeonatalTargetSelector';

const classifySingleTag = (name) => {
  const low = String(name || '').trim().toLowerCase();
  if (!low) return '';
  if (/(nicu|neonatal|ncu|newborn)/i.test(low)) return 'neonatal';
  if (/(delivery|labour|labor|obs|obstetric|gyn|gynecology|gynaecology|maternity|mch|anc|pnc|postnatal|postpartum)/i.test(low)) {
    return 'maternal';
  }
  return '';
};

/**
 * MultiVisitTypeSelect
 * Searchable multi-select dropdown for Bahmni visit types (e.g. Gyn + Labour).
 * Supports single or multiple selections, removable chips, inline Maternal/Neonatal
 * badges, and conflict warnings if Maternal and Neonatal types are mixed.
 */
const MultiVisitTypeSelect = ({
  id = 'bahmni-visit-type-select',
  value = [],
  onChange,
  options = [],
  placeholder = 'Select one or more visit types...',
  disabled = false,
  ariaLabel = 'Visit Types',
}) => {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const containerRef = useRef(null);
  const searchRef = useRef(null);

  const selected = useMemo(() => {
    if (Array.isArray(value)) {
      return value.map((v) => String(v || '').trim()).filter(Boolean);
    }
    const text = String(value || '').trim();
    if (!text) return [];
    return text
      .split(/[,;]+/)
      .map((s) => s.trim())
      .filter(Boolean);
  }, [value]);

  const selectedSet = useMemo(
    () => new Set(selected.map((s) => s.toLowerCase())),
    [selected]
  );

  // Merge provided options with any already-selected custom names so nothing disappears
  const allOptions = useMemo(() => {
    const map = new Map();
    (options || []).forEach((opt) => {
      const name = typeof opt === 'string' ? opt : opt?.value || opt?.name || opt?.label || '';
      const trimmed = String(name).trim();
      if (trimmed && !map.has(trimmed.toLowerCase())) {
        map.set(trimmed.toLowerCase(), trimmed);
      }
    });
    selected.forEach((s) => {
      if (!map.has(s.toLowerCase())) {
        map.set(s.toLowerCase(), s);
      }
    });
    return Array.from(map.values());
  }, [options, selected]);

  const filteredOptions = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return allOptions;
    return allOptions.filter((name) => name.toLowerCase().includes(q));
  }, [allOptions, query]);

  const programState = useMemo(
    () => classifyVisitTypesProgram(selected),
    [selected]
  );

  useEffect(() => {
    if (!open) return undefined;
    const onOutside = (e) => {
      if (containerRef.current && !containerRef.current.contains(e.target)) {
        setOpen(false);
      }
    };
    const onKey = (e) => {
      if (e.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', onOutside);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onOutside);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  useEffect(() => {
    if (open) {
      setTimeout(() => searchRef.current?.focus(), 10);
    } else {
      setQuery('');
    }
  }, [open]);

  const toggleItem = (name) => {
    if (disabled) return;
    const key = name.toLowerCase();
    const next = selectedSet.has(key)
      ? selected.filter((item) => item.toLowerCase() !== key)
      : [...selected, name];
    onChange?.(next);
  };

  const removeItem = (name, e) => {
    e?.stopPropagation();
    if (disabled) return;
    const key = name.toLowerCase();
    onChange?.(selected.filter((item) => item.toLowerCase() !== key));
  };

  return (
    <div ref={containerRef} className="relative">
      <div
        id={id}
        role="combobox"
        aria-label={ariaLabel}
        aria-expanded={open}
        aria-haspopup="listbox"
        tabIndex={disabled ? -1 : 0}
        onClick={() => !disabled && setOpen((v) => !v)}
        onKeyDown={(e) => {
          if (disabled) return;
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            setOpen((v) => !v);
          }
        }}
        className={`min-h-[42px] w-full px-3 py-1.5 rounded-xl border bg-white dark:bg-slate-900/90 text-sm flex items-center justify-between gap-2 transition-all ${
          disabled
            ? 'opacity-60 cursor-not-allowed border-slate-200 dark:border-slate-800'
            : open
            ? 'border-teal-500 ring-2 ring-teal-500/20 cursor-pointer'
            : programState === 'mixed'
            ? 'border-rose-400 dark:border-rose-600 cursor-pointer'
            : 'border-slate-300/90 dark:border-slate-700 hover:border-slate-400 dark:hover:border-slate-600 cursor-pointer'
        }`}
      >
        <div className="flex flex-wrap items-center gap-1.5 min-w-0 flex-1">
          {selected.length === 0 ? (
            <span className="text-xs text-slate-400 dark:text-slate-500 truncate">{placeholder}</span>
          ) : (
            selected.map((item) => {
              const tag = classifySingleTag(item);
              const chipTone =
                tag === 'neonatal'
                  ? 'bg-cyan-50 dark:bg-cyan-950/60 text-cyan-800 dark:text-cyan-200 border-cyan-200 dark:border-cyan-800/80'
                  : tag === 'maternal'
                  ? 'bg-teal-50 dark:bg-teal-950/60 text-teal-800 dark:text-teal-200 border-teal-200 dark:border-teal-800/80'
                  : 'bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-200 border-slate-200 dark:border-slate-700';
              return (
                <span
                  key={item}
                  className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-lg border text-xs font-semibold ${chipTone}`}
                >
                  <span className="truncate max-w-[140px]">{item}</span>
                  {!disabled && (
                    <button
                      type="button"
                      onClick={(e) => removeItem(item, e)}
                      aria-label={`Remove ${item}`}
                      className="opacity-70 hover:opacity-100 hover:text-rose-600 dark:hover:text-rose-400 transition-colors cursor-pointer"
                    >
                      <X className="w-3 h-3" />
                    </button>
                  )}
                </span>
              );
            })
          )}
        </div>
        <div className="flex items-center gap-1.5 shrink-0">
          {selected.length > 1 && (
            <span className="text-[10px] font-bold px-1.5 py-0.5 rounded-full bg-teal-100 dark:bg-teal-900/60 text-teal-700 dark:text-teal-300 tabular-nums">
              {selected.length}
            </span>
          )}
          <ChevronDown
            className={`w-4 h-4 text-slate-400 transition-transform duration-150 ${open ? 'rotate-180' : ''}`}
          />
        </div>
      </div>

      {programState === 'mixed' && (
        <p className="mt-1.5 text-[11px] font-medium text-rose-600 dark:text-rose-400 flex items-center gap-1">
          <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
          <span>Cannot mix Maternal and Neonatal visit types in one run. Keep only Maternal or only Neonatal types.</span>
        </p>
      )}
      {selected.length > 1 && programState !== 'mixed' && (
        <p className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
          Patients appearing in multiple selected visit types are merged into one record with all forms combined (no duplicates).
        </p>
      )}

      {open && (
        <div
          role="listbox"
          aria-multiselectable="true"
          aria-label={`${ariaLabel} options`}
          className="absolute z-40 mt-1.5 w-full rounded-2xl bg-white dark:bg-[#0e1525] border border-slate-200/90 dark:border-slate-700 shadow-dropdown overflow-hidden animate-in fade-in zoom-in-95 duration-100"
        >
          <div className="p-2 border-b border-slate-100 dark:border-slate-800 flex items-center gap-2">
            <Search className="w-3.5 h-3.5 text-slate-400 ml-1 shrink-0" />
            <input
              ref={searchRef}
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Filter visit types..."
              aria-label="Filter visit types"
              className="w-full text-xs bg-transparent text-slate-800 dark:text-slate-100 placeholder-slate-400 focus:outline-none py-1"
            />
            {selected.length > 0 && (
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  onChange?.([]);
                }}
                className="text-[10px] font-semibold text-slate-500 hover:text-rose-600 dark:hover:text-rose-400 px-1.5 py-0.5 rounded hover:bg-slate-100 dark:hover:bg-slate-800 shrink-0 cursor-pointer"
              >
                Clear
              </button>
            )}
          </div>

          <div className="max-h-56 overflow-y-auto p-1.5 space-y-0.5">
            {filteredOptions.length === 0 ? (
              <div className="px-3 py-4 text-center text-xs text-slate-400">
                No visit types match &ldquo;{query}&rdquo;
              </div>
            ) : (
              filteredOptions.map((name) => {
                const isChecked = selectedSet.has(name.toLowerCase());
                const tag = classifySingleTag(name);
                return (
                  <button
                    key={name}
                    type="button"
                    role="option"
                    aria-selected={isChecked}
                    onClick={() => toggleItem(name)}
                    className={`w-full flex items-center justify-between gap-2 px-2.5 py-2 rounded-xl text-xs transition-colors cursor-pointer text-left ${
                      isChecked
                        ? 'bg-teal-50/90 dark:bg-teal-950/50 text-teal-900 dark:text-teal-100 font-semibold'
                        : 'text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800/70'
                    }`}
                  >
                    <span className="flex items-center gap-2.5 min-w-0">
                      <span
                        className={`w-4 h-4 rounded-md border flex items-center justify-center shrink-0 transition-colors ${
                          isChecked
                            ? 'bg-teal-600 border-teal-600 text-white'
                            : 'border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-900'
                        }`}
                      >
                        {isChecked && <Check className="w-3 h-3 stroke-[3]" />}
                      </span>
                      <span className="truncate">{name}</span>
                    </span>
                    {tag && (
                      <span
                        className={`text-[10px] font-semibold px-1.5 py-0.5 rounded-md shrink-0 ${
                          tag === 'neonatal'
                            ? 'bg-cyan-100/80 dark:bg-cyan-900/50 text-cyan-700 dark:text-cyan-300'
                            : 'bg-teal-100/80 dark:bg-teal-900/50 text-teal-700 dark:text-teal-300'
                        }`}
                      >
                        {tag === 'neonatal' ? 'Neonatal' : 'Maternal'}
                      </span>
                    )}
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

export default MultiVisitTypeSelect;
