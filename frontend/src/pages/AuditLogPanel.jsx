import React, { useState, useEffect, useCallback, useMemo } from 'react';
import {
  ShieldCheck,
  RefreshCw,
  Download,
  Search,
  ArrowUpDown,
  AlignJustify,
  Rows3,
} from 'lucide-react';
import { Button, Badge, Skeleton } from '../ui';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../ui/ToastProvider';
import { useI18n } from '../context/I18nContext';

const CATEGORIES = [
  { key: 'all', labelKey: 'audit.catAll', fallback: 'All Events' },
  { key: 'auth', labelKey: 'audit.catAuth', fallback: 'Auth' },
  { key: 'users', labelKey: 'audit.catUsers', fallback: 'Users' },
  { key: 'connections', labelKey: 'audit.catConnections', fallback: 'Connections' },
  { key: 'jobs', labelKey: 'audit.catJobs', fallback: 'Jobs' },
];

const outcomeVariant = (outcome) => {
  const s = String(outcome || '').toLowerCase();
  if (s === 'success') return 'success';
  if (s === 'failed' || s === 'error') return 'danger';
  return 'warning';
};

const csvEscape = (value) => {
  const str = String(value ?? '');
  if (/[",\n\r]/.test(str)) {
    return `"${str.replace(/"/g, '""')}"`;
  }
  return str;
};

/**
 * AuditLogPanel
 * Enterprise Admin Security Audit Trail viewer with category filtering, search,
 * sortable columns, row density toggle, skeleton loading, and CSV export.
 */
const AuditLogPanel = () => {
  const { authHeader } = useAuth();
  const { showToast } = useToast();
  const { t } = useI18n();

  const [events, setEvents] = useState([]);
  const [loading, setLoading] = useState(true);
  const [category, setCategory] = useState('all');
  const [search, setSearch] = useState('');
  const [sortBy, setSortBy] = useState('created_at');
  const [sortDir, setSortDir] = useState('desc');
  const [dense, setDense] = useState(() => localStorage.getItem('imnid_table_density') === 'compact');

  const loadEvents = useCallback(async () => {
    setLoading(true);
    try {
      const params = new URLSearchParams({ limit: '250' });
      if (category !== 'all') params.set('category', category);
      const res = await fetch(`/api/settings/audit-logs?${params.toString()}`, {
        headers: authHeader(),
      });
      if (!res.ok) throw new Error(`Failed to load audit logs (${res.status})`);
      const data = await res.json();
      setEvents(data.events || []);
    } catch (err) {
      showToast(err.message || 'Could not load audit trail', 'error');
    } finally {
      setLoading(false);
    }
  }, [authHeader, category, showToast]);

  useEffect(() => {
    loadEvents();
  }, [loadEvents]);

  const toggleDensity = () => {
    setDense((prev) => {
      const next = !prev;
      localStorage.setItem('imnid_table_density', next ? 'compact' : 'comfortable');
      return next;
    });
  };

  const toggleSort = (col) => {
    if (sortBy === col) {
      setSortDir((prev) => (prev === 'asc' ? 'desc' : 'asc'));
    } else {
      setSortBy(col);
      setSortDir(col === 'created_at' ? 'desc' : 'asc');
    }
  };

  const filteredAndSorted = useMemo(() => {
    const q = search.trim().toLowerCase();
    const list = q
      ? events.filter((e) =>
          `${e.actor || ''} ${e.role || ''} ${e.action || ''} ${e.category || ''} ${e.target || ''} ${e.details || ''} ${e.status || ''}`
            .toLowerCase()
            .includes(q)
        )
      : [...events];

    list.sort((a, b) => {
      const av = String(a[sortBy] || '').toLowerCase();
      const bv = String(b[sortBy] || '').toLowerCase();
      if (av === bv) return 0;
      const cmp = av < bv ? -1 : 1;
      return sortDir === 'asc' ? cmp : -cmp;
    });
    return list;
  }, [events, search, sortBy, sortDir]);

  const handleExportCsv = () => {
    const headers = ['Timestamp', 'Actor', 'Role', 'Category', 'Action', 'Target', 'Status', 'Details'];
    const rows = filteredAndSorted.map((e) =>
      [e.created_at, e.actor, e.role, e.category, e.action, e.target, e.status, e.details]
        .map(csvEscape)
        .join(',')
    );
    const csv = [headers.join(','), ...rows].join('\n');
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `imnid-security-audit-trail-${new Date().toISOString().slice(0, 10)}.csv`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
    showToast(`Exported ${filteredAndSorted.length} audit events to CSV.`, 'success');
  };

  const cellPad = dense ? 'py-2' : 'py-3';

  return (
    <div className="bg-white dark:bg-[#0e1525] rounded-2xl border border-slate-200/90 dark:border-slate-800 shadow-card overflow-hidden">
      {/* Header */}
      <div className="p-5 sm:p-6 border-b border-slate-100 dark:border-slate-800/80 flex flex-wrap items-center justify-between gap-3 bg-gradient-to-r from-slate-50/80 via-white to-teal-50/25 dark:from-slate-900/70 dark:via-[#0e1525] dark:to-teal-950/20">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-teal-50 dark:bg-teal-950/60 border border-teal-200 dark:border-teal-800 flex items-center justify-center text-teal-700 dark:text-teal-300">
            <ShieldCheck className="w-5 h-5" />
          </div>
          <div>
            <h2 className="text-base font-bold text-slate-900 dark:text-slate-100">
              {t('audit.title', 'Security & Administration Audit Trail')}
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              {t(
                'audit.subtitle',
                'Immutable governance log of logins, user RBAC updates, encrypted vault changes, and job controls (secrets are never logged).'
              )}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="secondary"
            size="sm"
            icon={dense ? <Rows3 className="w-3.5 h-3.5" /> : <AlignJustify className="w-3.5 h-3.5" />}
            onClick={toggleDensity}
            title="Toggle table row density"
          >
            {dense ? t('common.compact', 'Compact') : t('common.comfortable', 'Comfortable')}
          </Button>
          <Button
            variant="secondary"
            size="sm"
            icon={<RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />}
            onClick={loadEvents}
            disabled={loading}
          >
            {t('common.refresh', 'Refresh')}
          </Button>
          <Button
            variant="primary"
            size="sm"
            icon={<Download className="w-3.5 h-3.5" />}
            onClick={handleExportCsv}
            disabled={filteredAndSorted.length === 0}
          >
            {t('common.exportCsv', 'Export CSV')}
          </Button>
        </div>
      </div>

      {/* Filter Bar */}
      <div className="px-5 py-3.5 bg-slate-50/75 dark:bg-slate-900/50 border-b border-slate-100 dark:border-slate-800/80 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Audit category filter">
          {CATEGORIES.map((c) => (
            <button
              key={c.key}
              type="button"
              onClick={() => setCategory(c.key)}
              className={`px-3 py-1.5 rounded-xl text-xs font-semibold border transition-all cursor-pointer ${
                category === c.key
                  ? 'bg-gradient-to-b from-teal-500 to-teal-600 text-white border-teal-600 shadow-xs'
                  : 'bg-white dark:bg-[#0e1525] text-slate-600 dark:text-slate-300 border-slate-200/90 dark:border-slate-700/80 hover:bg-slate-100 dark:hover:bg-slate-800'
              }`}
            >
              {t(c.labelKey, c.fallback)}
            </button>
          ))}
        </div>

        <div className="relative min-w-[220px] flex-1 max-w-xs">
          <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder={t('audit.searchPlaceholder', 'Search actor, action, target...')}
            aria-label="Search audit events"
            className="w-full pl-8 pr-3 py-2 text-xs rounded-xl border border-slate-200/90 dark:border-slate-700/90 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-teal-500/20 focus:border-teal-500 transition-all"
          />
        </div>
      </div>

      {/* Audit Table */}
      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="bg-slate-50 dark:bg-slate-850 border-b border-slate-200 dark:border-slate-800 text-slate-600 dark:text-slate-400 uppercase text-[11px]">
            <tr>
              <th className="px-5 py-3">
                <button
                  type="button"
                  onClick={() => toggleSort('created_at')}
                  className="inline-flex items-center gap-1 hover:text-slate-900 dark:hover:text-white cursor-pointer"
                >
                  <span>Timestamp (UTC)</span>
                  <ArrowUpDown className="w-3 h-3" />
                </button>
              </th>
              <th className="px-4 py-3">
                <button
                  type="button"
                  onClick={() => toggleSort('actor')}
                  className="inline-flex items-center gap-1 hover:text-slate-900 dark:hover:text-white cursor-pointer"
                >
                  <span>Actor</span>
                  <ArrowUpDown className="w-3 h-3" />
                </button>
              </th>
              <th className="px-4 py-3">
                <button
                  type="button"
                  onClick={() => toggleSort('category')}
                  className="inline-flex items-center gap-1 hover:text-slate-900 dark:hover:text-white cursor-pointer"
                >
                  <span>Category</span>
                  <ArrowUpDown className="w-3 h-3" />
                </button>
              </th>
              <th className="px-4 py-3">
                <button
                  type="button"
                  onClick={() => toggleSort('action')}
                  className="inline-flex items-center gap-1 hover:text-slate-900 dark:hover:text-white cursor-pointer"
                >
                  <span>Action</span>
                  <ArrowUpDown className="w-3 h-3" />
                </button>
              </th>
              <th className="px-4 py-3">Target</th>
              <th className="px-4 py-3">Outcome</th>
              <th className="px-5 py-3">Details</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
            {loading ? (
              Array.from({ length: 6 }).map((_, idx) => (
                <tr key={idx}>
                  <td colSpan={7} className="px-5 py-3">
                    <Skeleton variant="text" height={18} />
                  </td>
                </tr>
              ))
            ) : filteredAndSorted.length === 0 ? (
              <tr>
                <td colSpan={7} className="px-5 py-10 text-center text-slate-400">
                  {t('audit.empty', 'No security audit events recorded for this filter.')}
                </td>
              </tr>
            ) : (
              filteredAndSorted.map((ev) => (
                <tr
                  key={ev.id}
                  className="hover:bg-slate-50/70 dark:hover:bg-slate-850/60 transition-colors"
                >
                  <td className={`px-5 ${cellPad} font-mono text-[11px] text-slate-500 dark:text-slate-400 whitespace-nowrap tabular-nums`}>
                    {ev.created_at ? String(ev.created_at).replace('T', ' ').slice(0, 19) : '—'}
                  </td>
                  <td className={`px-4 ${cellPad} font-semibold text-slate-900 dark:text-slate-100 whitespace-nowrap`}>
                    <span>{ev.actor || 'system'}</span>
                    {ev.role && (
                      <span className="ml-1.5 text-[10px] font-normal text-slate-400">({ev.role})</span>
                    )}
                  </td>
                  <td className={`px-4 ${cellPad} whitespace-nowrap`}>
                    <span className="px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 font-mono text-[10px] uppercase">
                      {ev.category}
                    </span>
                  </td>
                  <td className={`px-4 ${cellPad} font-mono text-[11px] text-slate-800 dark:text-slate-200 whitespace-nowrap`}>
                    {ev.action}
                  </td>
                  <td className={`px-4 ${cellPad} font-mono text-[11px] text-slate-600 dark:text-slate-400 max-w-[180px] truncate`} title={ev.target || ''}>
                    {ev.target || '—'}
                  </td>
                  <td className={`px-4 ${cellPad} whitespace-nowrap`}>
                    <Badge variant={outcomeVariant(ev.status)}>{ev.status || 'success'}</Badge>
                  </td>
                  <td className={`px-5 ${cellPad} text-slate-600 dark:text-slate-400 max-w-sm truncate`} title={ev.details || ''}>
                    {ev.details || '—'}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
};

export default AuditLogPanel;
