import React, { useState, useEffect, useCallback, useMemo } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  Server,
  Activity,
  CheckCircle2,
  RefreshCw,
  ArrowRight,
  ArrowLeftRight,
  Database,
  FileSpreadsheet,
  Clock,
  Play,
  Calendar,
  Download,
  Filter,
  ChevronDown,
  ChevronUp,
  ArrowUpDown,
  AlignJustify,
  Rows3,
} from 'lucide-react';
import {
  PageHeader,
  Button,
  KpiCard,
  ServerTile,
  OperationsTable,
  AttentionNeeded,
  Tooltip,
  HorizontalBreakdownChart,
  DonutMetricChart,
  TrendBarAreaChart,
  Skeleton,
} from '../ui';
import { useConnections } from '../context/ConnectionContext';
import { useAuth } from '../context/AuthContext';
import { useI18n } from '../context/I18nContext';
import { fetchWithCache, readQueryCache, reportServiceHealth } from '../utils/queryCache';

const DATE_PRESETS = [
  { id: '1', label: 'Today', days: 1 },
  { id: '7', label: '7D', days: 7 },
  { id: '14', label: '14D', days: 14 },
  { id: '30', label: '30D', days: 30 },
  { id: '90', label: '90D', days: 90 },
  { id: 'all', label: 'All Time', days: null },
];

const SOURCE_FILTERS = [
  { id: 'all', label: 'All Sources' },
  { id: 'o3', label: 'OpenMRS 3' },
  { id: 'bahmni', label: 'Bahmni' },
  { id: 'smartcare', label: 'SmartCare → O3' },
  { id: 'data_management', label: 'Data Management' },
];

const QUICK_ACTIONS = [
  {
    label: 'OpenMRS 3 Pipeline',
    caption: 'FHIR & REST Tracker sync',
    to: '/interop/o3',
    icon: ArrowLeftRight,
    accent: 'from-teal-500/15 to-cyan-500/10 text-teal-600 dark:text-teal-400 border-teal-200/80 dark:border-teal-800/70',
    hover: 'hover:border-teal-300 dark:hover:border-teal-700',
  },
  {
    label: 'Bahmni Pipeline',
    caption: 'EMR maternal & NICU sync',
    to: '/interop/bahmni',
    icon: Database,
    accent: 'from-cyan-500/15 to-sky-500/10 text-cyan-600 dark:text-cyan-400 border-cyan-200/80 dark:border-cyan-800/70',
    hover: 'hover:border-cyan-300 dark:hover:border-cyan-700',
  },
  {
    label: 'HMIS Reporting',
    caption: '01.2 RMH, 04.2 NCH & registers',
    to: '/hmis',
    icon: FileSpreadsheet,
    accent: 'from-emerald-500/15 to-teal-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-200/80 dark:border-emerald-800/70',
    hover: 'hover:border-emerald-300 dark:hover:border-emerald-700',
  },
  {
    label: 'Sync Schedulers',
    caption: 'Automated daily & weekly jobs',
    to: '/interop/scheduler',
    icon: Clock,
    accent: 'from-violet-500/15 to-purple-500/10 text-violet-600 dark:text-violet-400 border-violet-200/80 dark:border-violet-800/70',
    hover: 'hover:border-violet-300 dark:hover:border-violet-700',
  },
  {
    label: 'DHIS2 Direct Sync',
    caption: 'Offline ↔ Online & NCF/NID',
    to: '/data-management/dhis2-sync',
    icon: RefreshCw,
    accent: 'from-blue-500/15 to-indigo-500/10 text-blue-600 dark:text-blue-400 border-blue-200/80 dark:border-blue-800/70',
    hover: 'hover:border-blue-300 dark:hover:border-blue-700',
  },
  {
    label: 'Database Backup',
    caption: 'OpenMRS 3 & Bahmni DB backups',
    to: '/server-management/db-backup',
    icon: Server,
    accent: 'from-sky-500/15 to-blue-500/10 text-sky-600 dark:text-sky-400 border-sky-200/80 dark:border-sky-800/70',
    hover: 'hover:border-sky-300 dark:hover:border-sky-700',
  },
];
const CHART_HEX_TO_TOKEN = {
  '#0d9488': 'var(--chart-teal)',
  '#059669': 'var(--chart-emerald)',
  '#f59e0b': 'var(--chart-amber)',
  '#d97706': 'var(--chart-amber)',
  '#6366f1': 'var(--chart-indigo)',
  '#4f46e5': 'var(--chart-indigo)',
  '#0284c7': 'var(--chart-sky)',
  '#e11d48': 'var(--chart-rose)',
};

const toThemeChartColor = (c) => CHART_HEX_TO_TOKEN[String(c || '').toLowerCase()] || c || 'var(--chart-teal)';

const DEFAULT_SOURCES = [
  { id: 'o3', label: 'OpenMRS 3 Pipeline', color: 'var(--chart-teal)', newborns: 0, maternal_or_other: 0, successful: 0, rejected: 0, runs: 0, success_rate_pct: 100.0 },
  { id: 'bahmni', label: 'Bahmni Pipeline', color: 'var(--chart-emerald)', newborns: 0, maternal_or_other: 0, successful: 0, rejected: 0, runs: 0, success_rate_pct: 100.0 },
  { id: 'smartcare', label: 'SmartCare → O3', color: 'var(--chart-amber)', newborns: 0, maternal_or_other: 0, successful: 0, rejected: 0, runs: 0, success_rate_pct: 100.0 },
  { id: 'data_management', label: 'Data Management', color: 'var(--chart-indigo)', newborns: 0, maternal_or_other: 0, successful: 0, rejected: 0, runs: 0, success_rate_pct: 100.0 },
];

function fmtIsoDate(d) {
  const pad = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

function presetDates(presetId) {
  if (presetId === 'all') return { start: '', end: '' };
  const days = Number(presetId) || 14;
  const end = new Date();
  const start = new Date();
  start.setDate(end.getDate() - (days - 1));
  return { start: fmtIsoDate(start), end: fmtIsoDate(end) };
}

/**
 * Operations Dashboard Page
 * Mature, date-filtered "health-tech operations" cockpit covering:
 * - System KPIs & Attention Needed alerts
 * - Unified Date Range + Source Domain filter bar (OpenMRS 3, Bahmni, SmartCare -> O3, Data Management)
 * - 4 Clickable Domain Scorecards (Newborns, Successful, Rejected, Success Rate %)
 * - Interactive Daily Sync Timeline (Newborns Synced, Successful, Rejected by Date) + Daily Ledger + CSV Export
 * - 8-Pathway Pipeline Comparison + Transfer Method Share Donut
 * - Recent Operations & Live Server Status
 */
const Dashboard = () => {
  const { authHeader } = useAuth();
  const { t } = useI18n();
  const {
    summary,
    loading: connLoading,
    secondsAgo,
    fetchStatus,
    testSingle,
    testAll,
    testingAll,
  } = useConnections();

  const [searchParams, setSearchParams] = useSearchParams();
  const [setupDismissed, setSetupDismissed] = useState(
    () => localStorage.getItem('imnid_setup_dismissed') === 'true'
  );
  const [stats, setStats] = useState(() => readQueryCache('dashboard:stats:default') || null);
  const [jobs, setJobs] = useState(() => readQueryCache('dashboard:jobs') || []);
  const [loadingStats, setLoadingStats] = useState(() => !readQueryCache('dashboard:stats:default'));

  // Unified Analytics Filters (URL-synced for bookmarking & sharing)
  const validPresets = new Set(['1', '7', '14', '30', '90', 'all', 'custom']);
  const validSources = new Set(['all', 'o3', 'bahmni', 'smartcare', 'data_management']);
  const validCohorts = new Set(['newborns', 'mothers', 'all']);

  const urlPreset = searchParams.get('preset');
  const urlStart = searchParams.get('start_date') || '';
  const urlEnd = searchParams.get('end_date') || '';
  const urlSource = searchParams.get('source');
  const urlCohort = searchParams.get('cohort');

  const initialPreset = validPresets.has(urlPreset)
    ? urlPreset
    : urlStart || urlEnd
    ? 'custom'
    : '14';
  const initialRange = useMemo(
    () => (initialPreset === 'custom' ? { start: urlStart, end: urlEnd } : presetDates(initialPreset)),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    []
  );

  const [datePreset, setDatePreset] = useState(initialPreset);
  const [startDate, setStartDate] = useState(urlStart || initialRange.start);
  const [endDate, setEndDate] = useState(urlEnd || initialRange.end);
  const [sourceFilter, setSourceFilter] = useState(validSources.has(urlSource) ? urlSource : 'all');
  const [cohortMode, setCohortMode] = useState(validCohorts.has(urlCohort) ? urlCohort : 'newborns');
  const [showLedger, setShowLedger] = useState(() => localStorage.getItem('imnid_show_daily_ledger') === 'true');
  const [showZeroDays, setShowZeroDays] = useState(false);
  const [ledgerSortBy, setLedgerSortBy] = useState('date');
  const [ledgerSortDir, setLedgerSortDir] = useState('desc');
  const [denseLedger, setDenseLedger] = useState(() => localStorage.getItem('imnid_table_density') === 'compact');

  // Sync analytics filters into URL query string without cluttering browser history
  useEffect(() => {
    const next = new URLSearchParams();
    if (datePreset && datePreset !== '14') next.set('preset', datePreset);
    if (datePreset === 'custom') {
      if (startDate) next.set('start_date', startDate);
      if (endDate) next.set('end_date', endDate);
    }
    if (sourceFilter && sourceFilter !== 'all') next.set('source', sourceFilter);
    if (cohortMode && cohortMode !== 'newborns') next.set('cohort', cohortMode);
    if (next.toString() !== searchParams.toString()) {
      setSearchParams(next, { replace: true });
    }
  }, [datePreset, startDate, endDate, sourceFilter, cohortMode, searchParams, setSearchParams]);

  const toggleLedgerDensity = () => {
    setDenseLedger((prev) => {
      const next = !prev;
      localStorage.setItem('imnid_table_density', next ? 'compact' : 'comfortable');
      return next;
    });
  };

  const toggleLedgerSort = (col) => {
    if (ledgerSortBy === col) {
      setLedgerSortDir((prev) => (prev === 'asc' ? 'desc' : 'asc'));
    } else {
      setLedgerSortBy(col);
      setLedgerSortDir('desc');
    }
  };

  const handleSelectPreset = (presetId) => {
    setDatePreset(presetId);
    const { start, end } = presetDates(presetId);
    setStartDate(start);
    setEndDate(end);
  };

  const handleCustomStart = (val) => {
    setDatePreset('custom');
    setStartDate(val);
  };

  const handleCustomEnd = (val) => {
    setDatePreset('custom');
    setEndDate(val);
  };

  // Load backend stats (with active date & source filters) and job executions
  const loadStatsAndJobs = useCallback(async () => {
    try {
      const headers = authHeader();
      const params = new URLSearchParams();
      if (sourceFilter && sourceFilter !== 'all') params.set('source', sourceFilter);
      if (datePreset === 'all') {
        // omit start/end/days for All Time
      } else if (startDate || endDate) {
        if (startDate) params.set('start_date', startDate);
        if (endDate) params.set('end_date', endDate);
      } else if (datePreset !== 'custom') {
        params.set('days', datePreset);
      }
      const statsUrl = `/api/dashboard/stats${params.toString() ? `?${params.toString()}` : ''}`;
      const statsKey = params.toString() ? `dashboard:stats:${params.toString()}` : 'dashboard:stats:default';

      const [nextStats, nextJobs] = await Promise.all([
        fetchWithCache(statsKey, async () => {
          const r = await fetch(statsUrl, { headers });
          if (!r.ok) return null;
          return r.json();
        }),
        fetchWithCache('dashboard:jobs', async () => {
          const r = await fetch('/api/jobs', { headers });
          if (!r.ok) return null;
          const jData = await r.json();
          return Array.isArray(jData) ? jData : jData.jobs || [];
        }),
      ]);
      if (nextStats) setStats(nextStats);
      if (nextJobs) setJobs(nextJobs);
      reportServiceHealth(true);
    } catch (e) {
      reportServiceHealth(false);
      console.error('Failed to load dashboard operational telemetry:', e);
    } finally {
      setLoadingStats(false);
    }
  }, [authHeader, datePreset, startDate, endDate, sourceFilter]);

  useEffect(() => {
    loadStatsAndJobs();
    const timer = setInterval(loadStatsAndJobs, 20000);
    return () => clearInterval(timer);
  }, [loadStatsAndJobs]);

  const handleRefreshAll = () => {
    loadStatsAndJobs();
    fetchStatus();
  };

  // KPI Calculations
  const totalJobsCount = stats?.job_stats?.total ?? jobs.length;
  const completedJobsCount =
    stats?.job_stats?.completed ?? jobs.filter((j) => j.status === 'completed').length;
  const runningJobsCount = jobs.filter((j) => j.status === 'running').length;

  const successRate =
    totalJobsCount > 0
      ? ((completedJobsCount / totalJobsCount) * 100).toFixed(1)
      : '100.0';

  const failedJobsList = useMemo(() => {
    return jobs.filter((j) => (j.status || '').toLowerCase() === 'failed');
  }, [jobs]);

  const syncAnalytics = stats?.sync_analytics || null;
  const sourceCards = syncAnalytics?.by_source || DEFAULT_SOURCES;
  const dailySeries = useMemo(() => syncAnalytics?.daily_series || [], [syncAnalytics]);

  // Daily chart points respecting active cohortMode (newborns | mothers | all)
  const dailyChartData = useMemo(() => {
    return dailySeries.map((day) => {
      const nb = Number(day.newborns_synced || 0);
      const mom = Number(day.mothers_synced ?? day.maternal_or_other_synced ?? 0);
      return {
        date: day.date,
        label: day.label,
        primary: cohortMode === 'mothers' ? mom : nb,
        middle: cohortMode === 'all' ? mom : 0,
        secondary: Number(day.rejected || 0),
        successful: Number(day.successful || 0),
        newborns: nb,
        mothers: mom,
        rejected: Number(day.rejected || 0),
        runs: Number(day.runs || 0),
        by_source: day.by_source || {},
      };
    });
  }, [dailySeries, cohortMode]);

  // Daily ledger rows (filtered & sortable)
  const dailyLedgerRows = useMemo(() => {
    const filtered = showZeroDays
      ? [...dailySeries]
      : dailySeries.filter(
          (d) =>
            Number(d.newborns_synced || 0) > 0 ||
            Number(d.mothers_synced ?? d.maternal_or_other_synced ?? 0) > 0 ||
            Number(d.successful || 0) > 0 ||
            Number(d.rejected || 0) > 0 ||
            Number(d.runs || 0) > 0
        );

    const getVal = (d) => {
      if (ledgerSortBy === 'date') return String(d.date || '');
      if (ledgerSortBy === 'newborns_synced') return Number(d.newborns_synced || 0);
      if (ledgerSortBy === 'mothers_synced') return Number(d.mothers_synced ?? d.maternal_or_other_synced ?? 0);
      if (ledgerSortBy === 'successful') return Number(d.successful || 0);
      if (ledgerSortBy === 'rejected') return Number(d.rejected || 0);
      if (ledgerSortBy === 'rate') {
        const s = Number(d.successful || 0);
        const r = Number(d.rejected || 0);
        return s + r > 0 ? s / (s + r) : 1;
      }
      return String(d.date || '');
    };

    filtered.sort((a, b) => {
      const av = getVal(a);
      const bv = getVal(b);
      if (av === bv) return 0;
      const cmp = av < bv ? -1 : 1;
      return ledgerSortDir === 'asc' ? cmp : -cmp;
    });
    return filtered;
  }, [dailySeries, showZeroDays, ledgerSortBy, ledgerSortDir]);

  // Chart 2: Pathway Breakdown (filtered by date & source)
  const pathwayChartItems = useMemo(() => {
    const pathways = syncAnalytics?.pathways || [
      { id: 'o3_full_sync', label: 'OpenMRS 3 → DHIS2 (Full Sync)', newborns: 0, maternal_or_other: 0, total: 0, errors: 0, runs: 0 },
      { id: 'o3_export_import', label: 'OpenMRS 3 → DHIS2 (Export / Import)', newborns: 0, maternal_or_other: 0, total: 0, errors: 0, runs: 0 },
      { id: 'bahmni_full_sync', label: 'Bahmni → DHIS2 (Full Sync)', newborns: 0, maternal_or_other: 0, total: 0, errors: 0, runs: 0 },
      { id: 'bahmni_export_import', label: 'Bahmni → DHIS2 (Export / Import)', newborns: 0, maternal_or_other: 0, total: 0, errors: 0, runs: 0 },
      { id: 'smartcare_to_o3', label: 'SmartCare → OpenMRS 3 Migration', newborns: 0, maternal_or_other: 0, total: 0, errors: 0, runs: 0 },
      { id: 'dhis2_offline_to_online', label: 'Offline → Online DHIS2 (Direct Sync)', newborns: 0, maternal_or_other: 0, total: 0, errors: 0, runs: 0 },
      { id: 'dhis2_export_import', label: 'DHIS2 Tracker (Export / Import)', newborns: 0, maternal_or_other: 0, total: 0, errors: 0, runs: 0 },
      { id: 'ncf_nid_redcap', label: 'NCF → NID & REDCap Sync', newborns: 0, maternal_or_other: 0, total: 0, errors: 0, runs: 0 },
    ];

    return pathways.map((p) => {
      const nb = Number(p.newborns || 0);
      const mom = Number(p.mothers ?? p.maternal_or_other ?? 0);
      const runTag = `${p.runs || 0} run${p.runs === 1 ? '' : 's'}`;
      const exportNote = p.export_only
        ? `${runTag} · LAN export`
        : p.exported_records > 0 && p.imported_records > 0
        ? `${runTag} · ${p.exported_records} exp`
        : runTag;

      if (cohortMode === 'newborns') {
        return {
          label: p.label,
          value: nb,
          secondaryValue: 0,
          displayTotal: nb,
          errors: Number(p.errors || 0),
          sublabel: exportNote,
        };
      }
      if (cohortMode === 'mothers') {
        return {
          label: p.label,
          value: 0,
          secondaryValue: mom,
          displayTotal: mom,
          errors: Number(p.errors || 0),
          sublabel: exportNote,
        };
      }
      return {
        label: p.label,
        value: nb,
        secondaryValue: mom,
        displayTotal: nb + mom,
        detailText: nb > 0 && mom > 0 ? `${nb} nb · ${mom} mom` : undefined,
        errors: Number(p.errors || 0),
        sublabel: exportNote,
      };
    });
  }, [syncAnalytics, cohortMode]);

  // Chart 3: Transfer Method Donut (scoped to active date, source & cohort)
  const methodDonutSegments = useMemo(() => {
    const methods = syncAnalytics?.by_method || [
      { id: 'emr_full_sync', label: 'O3 & Bahmni Full Sync', color: 'var(--chart-teal)', newborns: 0, mothers: 0, total: 0 },
      { id: 'emr_export_import', label: 'O3 & Bahmni Export / Import', color: 'var(--chart-emerald)', newborns: 0, mothers: 0, total: 0 },
      { id: 'smartcare_o3', label: 'SmartCare → OpenMRS 3', color: 'var(--chart-amber)', newborns: 0, mothers: 0, total: 0 },
      { id: 'dhis2_direct', label: 'Offline → Online DHIS2 Sync', color: 'var(--chart-indigo)', newborns: 0, mothers: 0, total: 0 },
      { id: 'dhis2_export_import', label: 'DHIS2 Export / Import & NCF', color: 'var(--chart-sky)', newborns: 0, mothers: 0, total: 0 },
    ];
    return methods.map((m) => ({
      label: m.label,
      value:
        cohortMode === 'newborns'
          ? Number(m.newborns || 0)
          : cohortMode === 'mothers'
          ? Number(m.mothers ?? m.maternal_or_other ?? 0)
          : Number(m.total || 0),
      color: toThemeChartColor(m.color),
    }));
  }, [syncAnalytics, cohortMode]);

  const periodTotals = syncAnalytics?.totals || {
    newborns_synced: 0,
    mothers_synced: 0,
    maternal_or_other_synced: 0,
    successful_records: 0,
    rejected_records: 0,
    success_rate_pct: 100.0,
    total_sync_runs: 0,
  };

  const totalSyncedCenter =
    cohortMode === 'newborns'
      ? Number(periodTotals.newborns_synced || 0)
      : cohortMode === 'mothers'
      ? Number(periodTotals.mothers_synced ?? periodTotals.maternal_or_other_synced ?? 0)
      : Number(periodTotals.successful_records || 0);

  const handleExportDailyCsv = () => {
    const headers = [
      'Date',
      'Newborns Synced',
      'Maternal/Other Synced',
      'Successful Total',
      'Rejected Total',
      'Success Rate (%)',
      'O3 Newborns',
      'O3 Successful',
      'O3 Rejected',
      'Bahmni Newborns',
      'Bahmni Successful',
      'Bahmni Rejected',
      'SmartCare Newborns',
      'SmartCare Successful',
      'SmartCare Rejected',
      'Data Mgmt Newborns',
      'Data Mgmt Successful',
      'Data Mgmt Rejected',
    ];
    const lines = [headers.join(',')];
    dailySeries.forEach((d) => {
      const succ = Number(d.successful || 0);
      const rej = Number(d.rejected || 0);
      const rate = succ + rej > 0 ? ((succ / (succ + rej)) * 100).toFixed(1) : '100.0';
      const s = d.by_source || {};
      const row = [
        d.date,
        d.newborns_synced || 0,
        d.maternal_or_other_synced || 0,
        succ,
        rej,
        rate,
        s.o3?.newborns || 0,
        s.o3?.successful || 0,
        s.o3?.rejected || 0,
        s.bahmni?.newborns || 0,
        s.bahmni?.successful || 0,
        s.bahmni?.rejected || 0,
        s.smartcare?.newborns || 0,
        s.smartcare?.successful || 0,
        s.smartcare?.rejected || 0,
        s.data_management?.newborns || 0,
        s.data_management?.successful || 0,
        s.data_management?.rejected || 0,
      ];
      lines.push(row.join(','));
    });
    const blob = new Blob([lines.join('\n') + '\n'], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `imnid_daily_sync_report_${startDate || 'all'}_to_${endDate || 'now'}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const activeSourceLabel =
    SOURCE_FILTERS.find((f) => f.id === sourceFilter)?.label || 'All Sources';

  return (
    <div className="space-y-6 w-full">
      {/* 1. Luminous Hero PageHeader with Breadcrumb, Title, Subtitle, and Primary Actions */}
      <PageHeader
        hero
        accent="teal"
        title={t('dashboard.title', 'Dashboard')}
        subtitle={t(
          'dashboard.subtitle',
          'Real-time overview of clinical interoperability pipelines, facility servers, and maternal-neonatal sync telemetry.'
        )}
        breadcrumbs={[{ label: t('nav.overview', 'Overview'), to: '/' }]}
        actions={
          <>
            <Tooltip content="Refresh telemetry now">
              <button
                type="button"
                onClick={handleRefreshAll}
                disabled={loadingStats || connLoading}
                className="inline-flex items-center gap-2 px-3.5 py-2.5 rounded-xl text-xs sm:text-sm font-semibold border border-slate-200/90 dark:border-slate-700/80 bg-white/95 dark:bg-slate-800/90 hover:bg-white dark:hover:bg-slate-800 text-slate-700 dark:text-slate-200 shadow-xs transition-all cursor-pointer"
                aria-label="Refresh telemetry"
              >
                <RefreshCw
                  className={`w-4 h-4 ${
                    loadingStats || connLoading ? 'animate-spin text-teal-600' : 'text-slate-500'
                  }`}
                />
                <span className="hidden sm:inline font-sans tabular-nums text-slate-500 dark:text-slate-400">
                  {secondsAgo}s ago
                </span>
              </button>
            </Tooltip>

            <Button
              variant="primary"
              onClick={testAll}
              loading={testingAll}
              icon={<Play className="w-4 h-4 fill-current" />}
              size="md"
            >
              {testingAll ? t('dashboard.testing', 'Testing Endpoints...') : t('dashboard.testAll', 'Test all connections')}
            </Button>
          </>
        }
      />

      {/* 2. KPI Cards Row (4 Columns in Responsive Grid) */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 sm:gap-5">
        <KpiCard
          title={t('dashboard.totalExecutions', 'Total Executions')}
          value={totalJobsCount}
          icon={<Activity className="w-4 h-4" />}
          variant="slate"
          loading={loadingStats}
        />
        <KpiCard
          title={t('dashboard.successful', 'Successful')}
          value={completedJobsCount}
          subtext={`${successRate}%`}
          icon={<CheckCircle2 className="w-4 h-4" />}
          variant="emerald"
          loading={loadingStats}
        />
        <KpiCard
          title={t('dashboard.activeWorkers', 'Active Workers')}
          value={runningJobsCount}
          icon={<RefreshCw className={`w-4 h-4 ${runningJobsCount > 0 ? 'animate-spin' : ''}`} />}
          variant="sky"
          loading={loadingStats}
          badge={
            runningJobsCount > 0 ? (
              <span className="inline-flex items-center gap-1 text-[11px] font-sans px-1.5 py-0.2 rounded-full bg-sky-100 dark:bg-sky-950 text-sky-700 dark:text-sky-300 font-bold border border-sky-200 dark:border-sky-800">
                RUNNING
              </span>
            ) : null
          }
        />
        <KpiCard
          title={t('dashboard.configuredServers', 'Configured Servers')}
          value={`${summary.connectedCount}/${summary.totalCount}`}
          icon={<Server className="w-4 h-4" />}
          variant={summary.overallHealth === 'operational' ? 'emerald' : summary.overallHealth === 'degraded' ? 'amber' : 'rose'}
          loading={connLoading}
        />
      </div>

      {/* 3. Attention Needed Strip */}
      <AttentionNeeded
        offlineServers={summary.offlineSystems}
        failedJobs={failedJobsList}
        onTestServer={testSingle}
      />

      {/* 3.2 First-Run Setup Checklist (shown on fresh installs until first syncs complete or dismissed) */}
      {!setupDismissed && !loadingStats && totalJobsCount === 0 && (
        <div className="bg-white dark:bg-slate-900 border border-teal-200 dark:border-teal-800/70 rounded-xl p-4 sm:p-5 shadow-card space-y-3">
          <div className="flex items-start justify-between gap-3">
            <div>
              <h2 className="text-sm font-bold text-slate-900 dark:text-slate-100">
                Welcome to IMNID Hub — Quick Setup Guide
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                Complete these 3 steps to start syncing clinical records and generating HMIS reports.
              </p>
            </div>
            <button
              type="button"
              onClick={() => {
                setSetupDismissed(true);
                localStorage.setItem('imnid_setup_dismissed', 'true');
              }}
              className="text-xs font-semibold text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 cursor-pointer"
            >
              Dismiss
            </button>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <Link
              to="/settings"
              className="p-3 rounded-lg border border-slate-200 dark:border-slate-800 hover:border-teal-400 dark:hover:border-teal-700 bg-slate-50/70 dark:bg-slate-850/60 transition-colors flex items-start gap-2.5"
            >
              <CheckCircle2
                className={`w-4 h-4 shrink-0 mt-0.5 ${
                  summary.connectedCount > 0 ? 'text-emerald-600 dark:text-emerald-400' : 'text-slate-400'
                }`}
              />
              <div>
                <div className="text-xs font-bold text-slate-800 dark:text-slate-100">
                  1. Configure Credentials Vault
                </div>
                <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
                  Save OpenMRS 3, Bahmni, DHIS2, or REDCap URLs &amp; logins in Settings.
                </p>
              </div>
            </Link>
            <button
              type="button"
              onClick={testAll}
              className="text-left p-3 rounded-lg border border-slate-200 dark:border-slate-800 hover:border-teal-400 dark:hover:border-teal-700 bg-slate-50/70 dark:bg-slate-850/60 transition-colors flex items-start gap-2.5 cursor-pointer"
            >
              <CheckCircle2
                className={`w-4 h-4 shrink-0 mt-0.5 ${
                  summary.overallHealth === 'operational' ? 'text-emerald-600 dark:text-emerald-400' : 'text-slate-400'
                }`}
              />
              <div>
                <div className="text-xs font-bold text-slate-800 dark:text-slate-100">
                  2. Verify Live Connections
                </div>
                <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
                  Click &ldquo;Test all connections&rdquo; above to confirm systems respond cleanly.
                </p>
              </div>
            </button>
            <Link
              to="/interop"
              className="p-3 rounded-lg border border-slate-200 dark:border-slate-800 hover:border-teal-400 dark:hover:border-teal-700 bg-slate-50/70 dark:bg-slate-850/60 transition-colors flex items-start gap-2.5"
            >
              <ArrowRight className="w-4 h-4 shrink-0 mt-0.5 text-teal-600 dark:text-teal-400" />
              <div>
                <div className="text-xs font-bold text-slate-800 dark:text-slate-100">
                  3. Run or Schedule First Sync
                </div>
                <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
                  Launch an OpenMRS 3 / Bahmni sync dry-run or set a daily schedule.
                </p>
              </div>
            </Link>
          </div>
        </div>
      )}

      {/* 3.5 Quick Actions Visual Launchpad */}
      <section aria-label="Quick Actions" className="space-y-2.5">
        <div className="flex items-center justify-between">
          <h2 className="text-xs font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">
            {t('dashboard.quickActions', 'Quick Actions')}
          </h2>
        </div>
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3">
          {QUICK_ACTIONS.map((qa) => {
            const Icon = qa.icon;
            return (
              <Link
                key={qa.to}
                to={qa.to}
                className={`group p-3.5 rounded-2xl border border-slate-200/80 dark:border-slate-800/90 bg-white dark:bg-[#0e1525] shadow-card hover:shadow-card-hover hover:-translate-y-0.5 transition-all duration-200 flex items-center gap-3 ${qa.hover}`}
              >
                <div className={`w-9 h-9 rounded-xl bg-gradient-to-br border flex items-center justify-center shrink-0 group-hover:scale-105 transition-transform ${qa.accent}`}>
                  <Icon className="w-4 h-4" />
                </div>
                <div className="min-w-0 flex-1">
                  <div className="text-xs font-bold text-slate-900 dark:text-white truncate">
                    {qa.label}
                  </div>
                  <div className="text-[11px] text-slate-500 dark:text-slate-400 truncate mt-0.5">
                    {qa.caption}
                  </div>
                </div>
              </Link>
            );
          })}
        </div>
      </section>

      {/* 4. Mature Date-Filtered Sync Command Center */}
      <section aria-label="Date-filtered sync analytics" className="space-y-4">
        {/* 4a. Unified Command Filter Bar (Date Presets + Date Pickers + Source Filter + Cohort + CSV Export) */}
        <div className="bg-white dark:bg-[#0e1525] border border-slate-200/80 dark:border-slate-800/90 rounded-2xl p-4 sm:p-5 shadow-card space-y-3.5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2.5">
              <span className="inline-flex items-center gap-1.5 text-xs font-bold text-slate-800 dark:text-slate-100">
                <Calendar className="w-4 h-4 text-teal-600 dark:text-teal-400" />
                {t('dashboard.dateWindow', 'Date Window:')}
              </span>
              <div
                role="group"
                aria-label="Date range presets"
                className="inline-flex flex-wrap rounded-xl p-1 bg-slate-100/90 dark:bg-slate-800/90 border border-slate-200/80 dark:border-slate-700/80 text-[11px] font-semibold"
              >
                {DATE_PRESETS.map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => handleSelectPreset(p.id)}
                    className={`px-2.5 py-1 rounded-lg transition-all cursor-pointer ${
                      datePreset === p.id
                        ? 'bg-gradient-to-b from-teal-500 to-teal-600 text-white shadow-xs'
                        : 'text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white'
                    }`}
                  >
                    {p.label}
                  </button>
                ))}
              </div>
              <div className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-xl border border-slate-200/90 dark:border-slate-700/80 bg-slate-50/90 dark:bg-slate-900/70 text-xs">
                <input
                  type="date"
                  aria-label="Analytics start date"
                  value={startDate}
                  onChange={(e) => handleCustomStart(e.target.value)}
                  className="bg-transparent text-slate-800 dark:text-slate-100 font-sans tabular-nums text-xs focus:outline-none"
                />
                <span className="text-slate-400 font-medium">→</span>
                <input
                  type="date"
                  aria-label="Analytics end date"
                  value={endDate}
                  onChange={(e) => handleCustomEnd(e.target.value)}
                  className="bg-transparent text-slate-800 dark:text-slate-100 font-sans tabular-nums text-xs focus:outline-none"
                />
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <div
                role="group"
                aria-label="Filter synced cohort"
                className="inline-flex rounded-xl p-1 bg-slate-100/90 dark:bg-slate-800/90 border border-slate-200/80 dark:border-slate-700/80 text-xs font-semibold"
              >
                <button
                  type="button"
                  onClick={() => setCohortMode('newborns')}
                  className={`px-2.5 py-1 rounded-lg transition-all cursor-pointer ${
                    cohortMode === 'newborns'
                      ? 'bg-gradient-to-b from-teal-500 to-teal-600 text-white shadow-xs'
                      : 'text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white'
                  }`}
                >
                  {t('dashboard.newborns', 'Newborns')}
                </button>
                <button
                  type="button"
                  onClick={() => setCohortMode('mothers')}
                  className={`px-2.5 py-1 rounded-lg transition-all cursor-pointer ${
                    cohortMode === 'mothers'
                      ? 'bg-gradient-to-b from-sky-500 to-sky-600 text-white shadow-xs'
                      : 'text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white'
                  }`}
                >
                  {t('dashboard.mothers', 'Mothers')}
                </button>
                <button
                  type="button"
                  onClick={() => setCohortMode('all')}
                  className={`px-2.5 py-1 rounded-lg transition-all cursor-pointer ${
                    cohortMode === 'all'
                      ? 'bg-gradient-to-b from-teal-500 to-teal-600 text-white shadow-xs'
                      : 'text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white'
                  }`}
                >
                  {t('dashboard.allPatients', 'All Patients')}
                </button>
              </div>
              <Button
                variant="secondary"
                size="sm"
                icon={<Download className="w-3.5 h-3.5" />}
                onClick={handleExportDailyCsv}
              >
                {t('dashboard.exportDailyCsv', 'Export Daily CSV')}
              </Button>
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 pt-2.5 border-t border-slate-100 dark:border-slate-800">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="inline-flex items-center gap-1 text-xs font-semibold text-slate-500 dark:text-slate-400 mr-1">
                <Filter className="w-3.5 h-3.5" />
                {t('dashboard.pipelineScope', 'Pipeline Scope:')}
              </span>
              {SOURCE_FILTERS.map((sf) => (
                <button
                  key={sf.id}
                  type="button"
                  onClick={() => setSourceFilter(sf.id)}
                  className={`px-2.5 py-1 rounded-full text-xs font-semibold border transition-colors cursor-pointer ${
                    sourceFilter === sf.id
                      ? 'bg-teal-50 dark:bg-teal-950/60 text-teal-800 dark:text-teal-200 border-teal-400 dark:border-teal-700'
                      : 'bg-slate-50 dark:bg-slate-850 text-slate-600 dark:text-slate-300 border-slate-200 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800'
                  }`}
                >
                  {sf.label}
                </button>
              ))}
            </div>

            <div className="flex flex-wrap items-center gap-3 text-xs font-sans tabular-nums">
              <span className="text-teal-700 dark:text-teal-400 font-bold">
                Newborns: {Number(periodTotals.newborns_synced || 0).toLocaleString()}
              </span>
              <span className="text-sky-700 dark:text-sky-400 font-bold">
                Mothers: {Number(periodTotals.mothers_synced ?? periodTotals.maternal_or_other_synced ?? 0).toLocaleString()}
              </span>
              <span className="text-emerald-700 dark:text-emerald-400 font-bold">
                Successful: {Number(periodTotals.successful_records || 0).toLocaleString()}
              </span>
              <span className="text-rose-600 dark:text-rose-400 font-bold">
                Rejected: {Number(periodTotals.rejected_records || 0).toLocaleString()}
              </span>
              <span className="px-2 py-0.5 rounded-full bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-200 font-semibold">
                {periodTotals.success_rate_pct ?? 100}% rate
              </span>
            </div>
          </div>
        </div>

        {/* 4b. 4 Clickable Source-Domain Scorecards (OpenMRS 3, Bahmni, SmartCare -> O3, Data Management) */}
        <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3.5">
          {loadingStats && !stats ? (
            Array.from({ length: 4 }).map((_, idx) => (
              <div
                key={idx}
                className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 space-y-3"
              >
                <Skeleton variant="text" width="60%" height={16} />
                <div className="grid grid-cols-4 gap-1.5">
                  <Skeleton variant="rect" height={44} />
                  <Skeleton variant="rect" height={44} />
                  <Skeleton variant="rect" height={44} />
                  <Skeleton variant="rect" height={44} />
                </div>
              </div>
            ))
          ) : (
          sourceCards.map((sc) => {
            const isSelected = sourceFilter === sc.id;
            return (
              <button
                key={sc.id}
                type="button"
                onClick={() => setSourceFilter(isSelected ? 'all' : sc.id)}
                className={`text-left p-4 rounded-2xl border transition-all duration-200 cursor-pointer shadow-card hover:shadow-card-hover hover:-translate-y-0.5 ${
                  isSelected
                    ? 'bg-teal-50/75 dark:bg-teal-950/35 border-teal-500 ring-2 ring-teal-500/25'
                    : 'bg-white dark:bg-[#0e1525] border-slate-200/80 dark:border-slate-800/90 hover:border-teal-400/70 dark:hover:border-teal-700'
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-2 text-xs font-bold text-slate-800 dark:text-slate-100 truncate">
                    <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ backgroundColor: toThemeChartColor(sc.color) }} />
                    {sc.label}
                  </span>
                  <span
                    className={`text-[10px] font-mono font-bold px-1.5 py-0.5 rounded-full ${
                      sc.rejected > 0
                        ? 'bg-amber-50 dark:bg-amber-950/50 text-amber-700 dark:text-amber-300 border border-amber-200 dark:border-amber-800'
                        : 'bg-emerald-50 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800'
                    }`}
                  >
                    {sc.success_rate_pct}%
                  </span>
                </div>

                <div className="mt-3 grid grid-cols-4 gap-1.5 text-center font-sans tabular-nums">
                  <div className="p-1.5 rounded-lg bg-slate-50 dark:bg-slate-850">
                    <div className="text-sm font-bold text-teal-700 dark:text-teal-400">
                      {Number(sc.newborns || 0).toLocaleString()}
                    </div>
                    <div className="text-[11px] text-slate-500">Newborns</div>
                  </div>
                  <div className="p-1.5 rounded-lg bg-slate-50 dark:bg-slate-850">
                    <div className="text-sm font-bold text-sky-700 dark:text-sky-400">
                      {Number(sc.mothers ?? sc.maternal_or_other ?? 0).toLocaleString()}
                    </div>
                    <div className="text-[11px] text-slate-500">Mothers</div>
                  </div>
                  <div className="p-1.5 rounded-lg bg-slate-50 dark:bg-slate-850">
                    <div className="text-sm font-bold text-emerald-700 dark:text-emerald-400">
                      {Number(sc.successful || 0).toLocaleString()}
                    </div>
                    <div className="text-[11px] text-slate-500">Success</div>
                  </div>
                  <div className="p-1.5 rounded-lg bg-slate-50 dark:bg-slate-850">
                    <div
                      className={`text-sm font-bold ${
                        sc.rejected > 0 ? 'text-rose-600 dark:text-rose-400' : 'text-slate-400'
                      }`}
                    >
                      {Number(sc.rejected || 0).toLocaleString()}
                    </div>
                    <div className="text-[11px] text-slate-500">Rejected</div>
                  </div>
                </div>
              </button>
            );
          })
          )}
        </div>

        {/* 4c. Interactive Daily Sync Timeline (Newborns, Mothers, Successful & Rejected by Date) */}
        <TrendBarAreaChart
          title={`Daily Sync Activity by Date — ${activeSourceLabel}`}
          subtitle="Day-by-day newborns synced, mothers synced, successful records, and rejected records (hover or click any date bar to pin breakdown)"
          data={dailyChartData}
          primaryLabel={cohortMode === 'mothers' ? 'Mothers Synced' : 'Newborns Synced'}
          middleLabel={cohortMode === 'all' ? 'Mothers / Maternal' : ''}
          secondaryLabel="Rejected"
          primaryColor={cohortMode === 'mothers' ? 'var(--chart-sky)' : 'var(--chart-teal)'}
          middleColor="var(--chart-sky)"
          secondaryColor="var(--chart-rose)"
          height={196}
          emptyText={`No completed sync records found for ${activeSourceLabel} in the selected date window.`}
          renderPointDetail={(pt) => {
            const s = pt.by_source || {};
            return (
              <div className="flex flex-wrap items-center justify-between gap-2 w-full">
                <div className="flex flex-wrap items-center gap-3 font-semibold text-slate-800 dark:text-slate-100">
                  <span className="px-2 py-0.5 rounded bg-teal-600 text-white text-[10px]">
                    {pt.date}
                  </span>
                  <span className="text-teal-700 dark:text-teal-400">Newborns: {pt.newborns}</span>
                  <span className="text-sky-700 dark:text-sky-400">Mothers: {pt.mothers}</span>
                  <span className="text-emerald-700 dark:text-emerald-400">Successful: {pt.successful}</span>
                  <span className="text-rose-600 dark:text-rose-400">Rejected: {pt.rejected}</span>
                </div>
                <div className="flex flex-wrap items-center gap-2.5 text-xs text-slate-500 dark:text-slate-400 font-sans">
                  <span>OpenMRS 3: {s.o3?.newborns || 0} Newborns / {s.o3?.mothers || 0} Mothers{s.o3?.rejected ? ` (${s.o3.rejected} rejected)` : ''}</span>
                  <span>·</span>
                  <span>Bahmni: {s.bahmni?.newborns || 0} Newborns / {s.bahmni?.mothers || 0} Mothers{s.bahmni?.rejected ? ` (${s.bahmni.rejected} rejected)` : ''}</span>
                  <span>·</span>
                  <span>SmartCare: {s.smartcare?.newborns || 0} / {s.smartcare?.mothers || 0}</span>
                  <span>·</span>
                  <span>Data Mgmt: {s.data_management?.newborns || 0} / {s.data_management?.mothers || 0}</span>
                </div>
              </div>
            );
          }}
        />

        {/* 4d. Collapsible Daily Sync Ledger Table (Date -> Newborns / Successful / Rejected / 4 Domains) */}
        <div className="bg-white dark:bg-[#0e1525] border border-slate-200/80 dark:border-slate-800/90 rounded-2xl shadow-card overflow-hidden">
          <div className="px-4 sm:px-5 py-3 border-b border-slate-100 dark:border-slate-800 flex flex-wrap items-center justify-between gap-2">
            <button
              type="button"
              onClick={() =>
                setShowLedger((prev) => {
                  const next = !prev;
                  localStorage.setItem('imnid_show_daily_ledger', String(next));
                  return next;
                })
              }
              aria-expanded={showLedger}
              className="flex items-center gap-2 text-xs font-bold text-slate-800 dark:text-slate-100 cursor-pointer"
            >
              {showLedger ? <ChevronUp className="w-4 h-4 text-teal-600" /> : <ChevronDown className="w-4 h-4 text-slate-400" />}
              <span>
                {t('dashboard.dailyLedger', 'Daily Sync Breakdown Ledger')} ({dailyLedgerRows.length} day{dailyLedgerRows.length === 1 ? '' : 's'})
              </span>
              {!showLedger && (
                <span className="text-[11px] font-medium text-teal-600 dark:text-teal-400 ml-1">
                  Click to expand table
                </span>
              )}
            </button>
            {showLedger && (
              <div className="flex items-center gap-3">
                <button
                  type="button"
                  onClick={toggleLedgerDensity}
                  className="inline-flex items-center gap-1 px-2 py-1 rounded-md border border-slate-200 dark:border-slate-700 text-[11px] font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 cursor-pointer"
                  title="Toggle row density"
                >
                  {denseLedger ? <Rows3 className="w-3 h-3" /> : <AlignJustify className="w-3 h-3" />}
                  <span>{denseLedger ? 'Compact' : 'Comfortable'}</span>
                </button>
                <label className="inline-flex items-center gap-1.5 text-[11px] text-slate-500 dark:text-slate-400 cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={showZeroDays}
                    onChange={(e) => setShowZeroDays(e.target.checked)}
                    className="rounded border-slate-300 text-teal-600 focus:ring-teal-500"
                  />
                  Show inactive dates
                </label>
              </div>
            )}
          </div>

          {showLedger && (
            <div className="overflow-x-auto max-h-[260px]">
              <table className="w-full text-left text-xs font-sans tabular-nums">
                <thead className="bg-slate-50 dark:bg-slate-850 border-b border-slate-200 dark:border-slate-800 text-slate-600 dark:text-slate-300 font-sans uppercase text-[11px] font-semibold sticky top-0">
                  <tr>
                    <th className="px-4 py-2.5">
                      <button type="button" onClick={() => toggleLedgerSort('date')} className="inline-flex items-center gap-1 hover:text-slate-900 dark:hover:text-white cursor-pointer">
                        <span>Date</span><ArrowUpDown className="w-3 h-3" />
                      </button>
                    </th>
                    <th className="px-3 py-2.5 text-right">
                      <button type="button" onClick={() => toggleLedgerSort('newborns_synced')} className="inline-flex items-center gap-1 hover:text-slate-900 dark:hover:text-white cursor-pointer ml-auto">
                        <span>Newborns</span><ArrowUpDown className="w-3 h-3" />
                      </button>
                    </th>
                    <th className="px-3 py-2.5 text-right">
                      <button type="button" onClick={() => toggleLedgerSort('mothers_synced')} className="inline-flex items-center gap-1 hover:text-slate-900 dark:hover:text-white cursor-pointer ml-auto">
                        <span>Mothers</span><ArrowUpDown className="w-3 h-3" />
                      </button>
                    </th>
                    <th className="px-3 py-2.5 text-right">
                      <button type="button" onClick={() => toggleLedgerSort('successful')} className="inline-flex items-center gap-1 hover:text-slate-900 dark:hover:text-white cursor-pointer ml-auto">
                        <span>Successful</span><ArrowUpDown className="w-3 h-3" />
                      </button>
                    </th>
                    <th className="px-3 py-2.5 text-right">
                      <button type="button" onClick={() => toggleLedgerSort('rejected')} className="inline-flex items-center gap-1 hover:text-slate-900 dark:hover:text-white cursor-pointer ml-auto">
                        <span>Rejected</span><ArrowUpDown className="w-3 h-3" />
                      </button>
                    </th>
                    <th className="px-3 py-2.5 text-right">
                      <button type="button" onClick={() => toggleLedgerSort('rate')} className="inline-flex items-center gap-1 hover:text-slate-900 dark:hover:text-white cursor-pointer ml-auto">
                        <span>Rate</span><ArrowUpDown className="w-3 h-3" />
                      </button>
                    </th>
                    <th className="px-3 py-2.5 text-right">OpenMRS 3</th>
                    <th className="px-3 py-2.5 text-right">Bahmni</th>
                    <th className="px-3 py-2.5 text-right">SmartCare → O3</th>
                    <th className="px-4 py-2.5 text-right">Data Mgmt</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {loadingStats && !stats ? (
                    Array.from({ length: 4 }).map((_, idx) => (
                      <tr key={idx}>
                        <td colSpan={10} className="px-4 py-2.5">
                          <Skeleton variant="text" height={16} />
                        </td>
                      </tr>
                    ))
                  ) : dailyLedgerRows.length === 0 ? (
                    <tr>
                      <td colSpan={10} className="px-4 py-6 text-center font-sans text-slate-400">
                        No completed sync activity in this date window. Toggle &ldquo;Show inactive dates&rdquo; or widen the date range.
                      </td>
                    </tr>
                  ) : (
                    dailyLedgerRows.map((d) => {
                      const succ = Number(d.successful || 0);
                      const rej = Number(d.rejected || 0);
                      const rate = succ + rej > 0 ? ((succ / (succ + rej)) * 100).toFixed(1) : '100.0';
                      const s = d.by_source || {};
                      const rowPad = denseLedger ? 'py-1.5' : 'py-2.5';
                      const fmtCell = (obj) => {
                        const nb = Number(obj?.newborns || 0);
                        const mom = Number(obj?.mothers ?? obj?.maternal_or_other ?? 0);
                        const ok = Number(obj?.successful || 0);
                        const r = Number(obj?.rejected || 0);
                        if (ok === 0 && r === 0) return '—';
                        const primaryVal = cohortMode === 'newborns' ? nb : cohortMode === 'mothers' ? mom : ok;
                        return `${primaryVal}${r > 0 ? ` (${r} rej)` : ''}`;
                      };
                      return (
                        <tr key={d.date} className="hover:bg-slate-50/70 dark:hover:bg-slate-850/60">
                          <td className={`px-4 ${rowPad} font-semibold text-slate-800 dark:text-slate-100`}>{d.date}</td>
                          <td className={`px-3 ${rowPad} text-right font-bold text-teal-700 dark:text-teal-400`}>{d.newborns_synced || 0}</td>
                          <td className={`px-3 ${rowPad} text-right font-bold text-sky-700 dark:text-sky-400`}>{d.mothers_synced ?? d.maternal_or_other_synced ?? 0}</td>
                          <td className={`px-3 ${rowPad} text-right font-bold text-emerald-700 dark:text-emerald-400`}>{succ}</td>
                          <td className={`px-3 ${rowPad} text-right font-bold ${rej > 0 ? 'text-rose-600 dark:text-rose-400' : 'text-slate-400'}`}>{rej}</td>
                          <td className={`px-3 ${rowPad} text-right text-slate-600 dark:text-slate-300`}>{rate}%</td>
                          <td className={`px-3 ${rowPad} text-right text-slate-700 dark:text-slate-300`}>{fmtCell(s.o3)}</td>
                          <td className={`px-3 ${rowPad} text-right text-slate-700 dark:text-slate-300`}>{fmtCell(s.bahmni)}</td>
                          <td className={`px-3 ${rowPad} text-right text-slate-700 dark:text-slate-300`}>{fmtCell(s.smartcare)}</td>
                          <td className={`px-4 ${rowPad} text-right text-slate-700 dark:text-slate-300`}>{fmtCell(s.data_management)}</td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
          )}
        </div>

        {/* 4e. Two Complementary Pathway & Transfer Method Charts (7/5 Grid) */}
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 lg:gap-6">
          <div className="lg:col-span-7">
            <HorizontalBreakdownChart
              title={
                cohortMode === 'newborns'
                  ? t('dashboard.pathwayTitleNewborns', 'Newborns Synced by Pipeline & Method')
                  : cohortMode === 'mothers'
                  ? t('dashboard.pathwayTitleMothers', 'Mothers Synced by Pipeline & Method')
                  : t('dashboard.pathwayTitleAll', 'Newborns & Mothers Synced by Pipeline & Method')
              }
              subtitle={`${activeSourceLabel} • ${startDate && endDate ? `${startDate} to ${endDate}` : 'All Time'}`}
              items={pathwayChartItems}
              valueSuffix={cohortMode === 'newborns' ? ' nb' : cohortMode === 'mothers' ? ' mom' : ' rec'}
              primaryLegend={cohortMode === 'mothers' ? undefined : 'Newborns (NICU / NCF / NID)'}
              secondaryLegend={cohortMode === 'newborns' ? undefined : 'Mothers (Maternal / Delivery / MID)'}
            />
          </div>
          <div className="lg:col-span-5">
            <DonutMetricChart
              title={
                cohortMode === 'newborns'
                  ? t('dashboard.methodTitleNewborns', 'Newborns Synced by Transfer Method')
                  : cohortMode === 'mothers'
                  ? t('dashboard.methodTitleMothers', 'Mothers Synced by Transfer Method')
                  : t('dashboard.methodTitleAll', 'Synced Records by Transfer Method')
              }
              subtitle={`${activeSourceLabel} • ${periodTotals.rejected_records || 0} rejected in window`}
              segments={methodDonutSegments}
              centerValue={totalSyncedCenter.toLocaleString()}
              centerLabel={cohortMode === 'newborns' ? 'Newborns' : cohortMode === 'mothers' ? 'Mothers' : 'Patients'}
            />
          </div>
        </div>
      </section>

      {/* 5. Two-Column Operational Layout: Recent Operations & Server Status */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 lg:gap-6 items-start">
        <section aria-label="Recent operations" className="lg:col-span-7 xl:col-span-7">
          <OperationsTable jobs={jobs} title={t('dashboard.recentOperations', 'Recent Operations')} limit={8} />
        </section>

        <section aria-label="Server status" className="lg:col-span-5 xl:col-span-5 space-y-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <h2 className="text-base font-semibold text-slate-900 dark:text-slate-100 tracking-tight">
                {t('dashboard.serverStatus', 'Server Status')}
              </h2>
              <span className="text-xs font-sans tabular-nums font-semibold px-2 py-0.5 rounded-full bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 border border-slate-200 dark:border-slate-700">
                {summary.totalCount}
              </span>
            </div>
            <Link
              to="/settings"
              className="text-xs font-semibold text-teal-600 dark:text-teal-400 hover:text-teal-700 dark:hover:text-teal-300 flex items-center gap-1"
            >
              <span>Manage</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </Link>
          </div>

          <div className="space-y-2.5">
            {(summary?.systems || summary?.list || []).map((sys) => (
              <ServerTile
                key={sys.key}
                server={sys}
                onTest={testSingle}
                isTesting={sys.isTesting}
              />
            ))}
          </div>
        </section>
      </div>
    </div>
  );
};

export default Dashboard;
