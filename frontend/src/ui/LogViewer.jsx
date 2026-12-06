import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Copy, Download, Check, Terminal, Search, X, ChevronsUp } from 'lucide-react';
import IconButton from './IconButton';

const WINDOW_STEP = 500;

const classifyLine = (line) => {
  if (!line) return { level: 'INFO', style: 'text-slate-300 dark:text-slate-300' };
  const text = typeof line === 'string' ? line : `${line?.level || ''} ${line?.text || line?.line || ''}`;
  const upper = String(text).toUpperCase();

  const isZeroFailure =
    /\b0\s+(?:\w+\s+)?(?:errors?|failures?|failed|exceptions?)\b/i.test(text) ||
    /(?:errors?|row_errors?|failures?|failed|exceptions?)\s*['"]?\s*[:=]\s*0\b/i.test(text) ||
    /\b(?:failed to sync)\s*:\s*0\b/i.test(text) ||
    upper.includes('100% SUCCESS') ||
    upper.includes('ZERO ERRORS') ||
    upper.includes('0 ERROR') ||
    upper.includes('ERRORS: 0') ||
    upper.includes('ERROR: 0');

  if (
    isZeroFailure ||
    (upper.includes('FINISHED') && !/\b[1-9]\d*\s+(?:\w+\s+)?(?:errors?|failures?|failed)\b/i.test(text)) ||
    (upper.includes('COMPLETE') && !/\b[1-9]\d*\s+(?:\w+\s+)?(?:errors?|failures?|failed)\b/i.test(text)) ||
    upper.includes('SUCCESSFULLY') ||
    text.includes('✓')
  ) {
    return { level: 'INFO', style: 'text-emerald-400 dark:text-emerald-400 font-semibold' };
  }

  if (upper.includes('ERROR') || upper.includes('FAIL') || upper.includes('EXCEPTION') || upper.includes('TRACEBACK')) {
    return { level: 'ERROR', style: 'text-rose-400 dark:text-rose-400 bg-rose-950/25' };
  }

  if (upper.includes('WARN') || upper.includes('NOTICE')) {
    return { level: 'WARN', style: 'text-amber-300 dark:text-amber-300' };
  }

  return { level: 'INFO', style: 'text-slate-300 dark:text-slate-300' };
};

const formatRawLine = (line) => {
  if (!line) return '';
  if (typeof line === 'string') return line;
  return `[${line.timestamp || ''}] [${line.level || 'INFO'}] ${line.text || line.line || JSON.stringify(line)}`;
};

const highlightMatches = (text, query) => {
  if (!query) return text;
  const escaped = query.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const parts = String(text).split(new RegExp(`(${escaped})`, 'gi'));
  return parts.map((part, idx) =>
    part.toLowerCase() === query.toLowerCase() ? (
      <mark key={idx} className="bg-amber-400/30 text-amber-100 rounded-xs px-0.5">
        {part}
      </mark>
    ) : (
      <React.Fragment key={idx}>{part}</React.Fragment>
    )
  );
};

/**
 * LogViewer Component
 * Enterprise streaming log viewer with level filters (ALL/ERROR/WARN/INFO),
 * live search with match highlighting, windowed rendering for 20,000+ line logs,
 * auto-scroll toggle, copy, and download.
 */
const LogViewer = ({
  logs = [],
  title = 'Execution Logs',
  maxHeight = '320px',
  logFileName = 'job_logs.log',
  className = '',
}) => {
  const containerRef = useRef(null);
  const [autoScroll, setAutoScroll] = useState(true);
  const [copied, setCopied] = useState(false);
  const [levelFilter, setLevelFilter] = useState('ALL');
  const [searchQuery, setSearchQuery] = useState('');
  const [visibleLimit, setVisibleLimit] = useState(WINDOW_STEP);

  const normalizedLines = useMemo(() => {
    const out = [];
    for (let idx = 0; idx < logs.length; idx += 1) {
      const line = logs[idx];
      if (!line) continue;
      const isObj = typeof line === 'object' && line !== null;
      const displayText = isObj ? line.text || line.line || JSON.stringify(line) : String(line);
      const { level, style } = classifyLine(line);
      out.push({
        idx,
        raw: line,
        isObj,
        timestamp: isObj ? line.timestamp : null,
        explicitLevel: isObj ? line.level : null,
        displayText,
        level,
        style,
        searchable: `${isObj && line.timestamp ? line.timestamp : ''} ${isObj && line.level ? line.level : ''} ${displayText}`.toLowerCase(),
      });
    }
    return out;
  }, [logs]);

  const counts = useMemo(() => {
    const c = { ALL: normalizedLines.length, ERROR: 0, WARN: 0, INFO: 0 };
    for (const item of normalizedLines) {
      if (item.level === 'ERROR') c.ERROR += 1;
      else if (item.level === 'WARN') c.WARN += 1;
      else c.INFO += 1;
    }
    return c;
  }, [normalizedLines]);

  const trimmedQuery = searchQuery.trim();
  const filteredLines = useMemo(() => {
    const q = trimmedQuery.toLowerCase();
    return normalizedLines.filter((item) => {
      if (levelFilter !== 'ALL' && item.level !== levelFilter) return false;
      if (q && !item.searchable.includes(q)) return false;
      return true;
    });
  }, [normalizedLines, levelFilter, trimmedQuery]);

  // Windowed tail rendering keeps the DOM light even for 20,000+ line logs
  const hiddenCount = Math.max(0, filteredLines.length - visibleLimit);
  const visibleLines = useMemo(
    () => (hiddenCount > 0 ? filteredLines.slice(filteredLines.length - visibleLimit) : filteredLines),
    [filteredLines, hiddenCount, visibleLimit]
  );

  useEffect(() => {
    if (autoScroll && containerRef.current) {
      containerRef.current.scrollTop = containerRef.current.scrollHeight;
    }
  }, [visibleLines.length, autoScroll]);

  const handleCopy = () => {
    const source = levelFilter !== 'ALL' || trimmedQuery ? filteredLines.map((l) => l.raw) : logs;
    const raw = source.map(formatRawLine).filter(Boolean).join('\n');
    if (navigator.clipboard?.writeText) {
      navigator.clipboard.writeText(raw);
    }
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const handleDownload = () => {
    const raw = logs.map(formatRawLine).filter(Boolean).join('\n');
    const blob = new Blob([raw], { type: 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = logFileName;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  };

  const isFiltered = levelFilter !== 'ALL' || trimmedQuery.length > 0;

  return (
    <div
      className={`rounded-md border border-slate-800 bg-slate-950 text-slate-200 overflow-hidden font-mono text-xs shadow-md flex flex-col ${className}`}
    >
      {/* Header bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2 bg-slate-900 border-b border-slate-800 text-[11px] text-slate-400 select-none">
        <div className="flex items-center gap-2 min-w-0">
          <Terminal className="w-3.5 h-3.5 text-teal-400 shrink-0" />
          <span className="font-semibold text-slate-300 truncate">{title}</span>
          <span className="text-[10px] bg-slate-800 px-1.5 py-0.5 rounded text-slate-300 tabular-nums shrink-0">
            {isFiltered ? `${filteredLines.length} / ${normalizedLines.length} lines` : `${normalizedLines.length} lines`}
          </span>
        </div>

        <div className="flex items-center gap-2">
          <label className="flex items-center gap-1.5 cursor-pointer text-slate-400 hover:text-slate-200 transition-colors">
            <input
              type="checkbox"
              checked={autoScroll}
              onChange={(e) => setAutoScroll(e.target.checked)}
              className="rounded bg-slate-800 border-slate-700 text-teal-500 focus:ring-0 w-3 h-3"
            />
            <span>Auto-scroll</span>
          </label>

          <IconButton
            variant="ghost"
            size="xs"
            ariaLabel="Copy logs"
            title={isFiltered ? 'Copy filtered logs' : 'Copy all logs'}
            onClick={handleCopy}
            className="text-slate-400 hover:text-white hover:bg-slate-800"
          >
            {copied ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
          </IconButton>

          <IconButton
            variant="ghost"
            size="xs"
            ariaLabel="Download log file"
            title="Download full log file"
            onClick={handleDownload}
            className="text-slate-400 hover:text-white hover:bg-slate-800"
          >
            <Download className="w-3.5 h-3.5" />
          </IconButton>
        </div>
      </div>

      {/* Filter & Search Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-1.5 bg-slate-900/70 border-b border-slate-800/80 text-[11px]">
        <div className="flex items-center gap-1" role="group" aria-label="Filter log level">
          {[
            { key: 'ALL', label: 'All', activeCls: 'bg-slate-700 text-white border-slate-600' },
            { key: 'ERROR', label: 'Errors', activeCls: 'bg-rose-900/70 text-rose-200 border-rose-700' },
            { key: 'WARN', label: 'Warnings', activeCls: 'bg-amber-900/60 text-amber-200 border-amber-700' },
            { key: 'INFO', label: 'Info', activeCls: 'bg-teal-900/60 text-teal-200 border-teal-700' },
          ].map((lvl) => (
            <button
              key={lvl.key}
              type="button"
              onClick={() => {
                setLevelFilter(lvl.key);
                setVisibleLimit(WINDOW_STEP);
              }}
              className={`px-2 py-0.5 rounded border text-[10px] font-semibold transition cursor-pointer tabular-nums ${
                levelFilter === lvl.key
                  ? lvl.activeCls
                  : 'bg-slate-950/60 text-slate-400 border-slate-800 hover:text-slate-200'
              }`}
            >
              {lvl.label} ({counts[lvl.key]})
            </button>
          ))}
        </div>

        <div className="relative flex-1 min-w-[160px] max-w-xs">
          <Search className="w-3 h-3 text-slate-500 absolute left-2 top-1/2 -translate-y-1/2 pointer-events-none" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => {
              setSearchQuery(e.target.value);
              setVisibleLimit(WINDOW_STEP);
            }}
            placeholder="Search log lines..."
            aria-label="Search log lines"
            className="w-full pl-6 pr-6 py-1 rounded bg-slate-950 border border-slate-800 text-[11px] text-slate-200 placeholder:text-slate-500 focus:outline-none focus:border-teal-500"
          />
          {searchQuery && (
            <button
              type="button"
              onClick={() => setSearchQuery('')}
              aria-label="Clear log search"
              className="absolute right-1.5 top-1/2 -translate-y-1/2 text-slate-500 hover:text-slate-200 cursor-pointer"
            >
              <X className="w-3 h-3" />
            </button>
          )}
        </div>
      </div>

      {/* Log body */}
      <div
        ref={containerRef}
        style={{ maxHeight }}
        className="p-3 overflow-y-auto space-y-1 font-mono text-[11px] leading-relaxed select-text"
      >
        {hiddenCount > 0 && (
          <div className="flex flex-wrap items-center justify-between gap-2 px-2.5 py-1.5 mb-2 rounded bg-slate-900 border border-slate-800 text-[11px] text-slate-400">
            <span className="flex items-center gap-1.5">
              <ChevronsUp className="w-3.5 h-3.5 text-teal-400" />
              Showing latest {visibleLines.length.toLocaleString()} of {filteredLines.length.toLocaleString()} lines ({hiddenCount.toLocaleString()} earlier hidden for performance)
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setVisibleLimit((prev) => prev + WINDOW_STEP)}
                className="text-teal-400 hover:underline font-semibold cursor-pointer"
              >
                Load {Math.min(WINDOW_STEP, hiddenCount)} earlier
              </button>
              <button
                type="button"
                onClick={() => setVisibleLimit(filteredLines.length)}
                className="text-slate-300 hover:text-white hover:underline cursor-pointer"
              >
                Show all
              </button>
            </div>
          </div>
        )}

        {normalizedLines.length === 0 ? (
          <p className="text-slate-500 italic py-4 text-center">Waiting for job output...</p>
        ) : visibleLines.length === 0 ? (
          <p className="text-slate-500 italic py-4 text-center">
            No log lines match the current filter{trimmedQuery ? ` "${trimmedQuery}"` : ''}.
          </p>
        ) : (
          visibleLines.map((item) => (
            <div key={item.idx} className={`px-1 py-0.5 rounded-xs transition-colors ${item.style}`}>
              {item.isObj ? (
                <span>
                  {item.timestamp && <span className="opacity-50 mr-2">[{item.timestamp}]</span>}
                  {item.explicitLevel && (
                    <span className="font-bold opacity-75 mr-2">[{item.explicitLevel}]</span>
                  )}
                  <span>{highlightMatches(item.displayText, trimmedQuery)}</span>
                </span>
              ) : (
                <span>{highlightMatches(item.displayText, trimmedQuery)}</span>
              )}
            </div>
          ))
        )}
      </div>
    </div>
  );
};

export default LogViewer;
