import React, { useState, useEffect, useCallback, useMemo } from 'react';
import { Link } from 'react-router-dom';
import {
  Server,
  Activity,
  CheckCircle2,
  XCircle,
  AlertTriangle,
  RefreshCw,
  Zap,
  Database,
  ArrowLeftRight,
  Boxes,
  FileSpreadsheet,
  Clock,
  ArrowRight,
  Info,
  ShieldCheck,
  Play,
  RotateCcw,
} from 'lucide-react';
import {
  PageHeader,
  Button,
  KpiCard,
  ServerTile,
  OperationsTable,
  AttentionNeeded,
  Tooltip,
  Skeleton,
  HorizontalBreakdownChart,
  DonutMetricChart,
} from '../ui';
import { useConnections } from '../context/ConnectionContext';
import { useAuth } from '../context/AuthContext';
import { useI18n } from '../context/I18nContext';

/**
 * Operations Dashboard Page
 * High-legibility "health-tech operations" cockpit.
 *
 * Scannable in 5 seconds:
 * 1. "Is the system healthy?" -> KPI strip + overall connection counter
 * 2. "What needs my attention?" -> Collapsible "Attention Needed" warning strip
 * 3. "What do I do next?" -> Quick launch module cards + Test All connections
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

  const [stats, setStats] = useState(null);
  const [jobs, setJobs] = useState([]);
  const [loadingStats, setLoadingStats] = useState(true);
  const [cohortMode, setCohortMode] = useState('newborns'); // 'newborns' | 'all'

  // Load backend stats and job executions
  const loadStatsAndJobs = useCallback(async () => {
    try {
      const headers = authHeader();
      const [statsRes, jobsRes] = await Promise.all([
        fetch('/api/dashboard/stats', { headers }),
        fetch('/api/jobs', { headers }),
      ]);
      if (statsRes.ok) setStats(await statsRes.json());
      if (jobsRes.ok) {
        const jData = await jobsRes.json();
        setJobs(Array.isArray(jData) ? jData : jData.jobs || []);
      }
    } catch (e) {
      console.error('Failed to load dashboard operational telemetry:', e);
    } finally {
      setLoadingStats(false);
    }
  }, [authHeader]);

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
  const failedJobsCount =
    stats?.job_stats?.failed ?? jobs.filter((j) => j.status === 'failed' || j.status === 'canceled').length;
  const runningJobsCount = jobs.filter((j) => j.status === 'running').length;

  const successRate =
    totalJobsCount > 0
      ? ((completedJobsCount / totalJobsCount) * 100).toFixed(1)
      : '100.0';

  const failedJobsList = useMemo(() => {
    return jobs.filter((j) => (j.status || '').toLowerCase() === 'failed');
  }, [jobs]);

  const syncAnalytics = stats?.sync_analytics || null;

  // Chart 1: Synced Newborns & Patients across all 8 pipelines (O3, Bahmni, SmartCare, DHIS2, NCF/REDCap)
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
      const other = Number(p.maternal_or_other || 0);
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
      return {
        label: p.label,
        value: nb,
        secondaryValue: other,
        displayTotal: nb + other,
        detailText: nb > 0 && other > 0 ? `${nb} nb · ${other} mat` : undefined,
        errors: Number(p.errors || 0),
        sublabel: exportNote,
      };
    });
  }, [syncAnalytics, cohortMode]);

  // Chart 2: Synced Volume Share by Source & Method (Full Sync vs Export/Import vs SmartCare vs Offline->Online DHIS2)
  const methodDonutSegments = useMemo(() => {
    const methods = syncAnalytics?.by_method || [
      { id: 'emr_full_sync', label: 'O3 & Bahmni Full Sync', color: '#0d9488', newborns: 0, total: 0 },
      { id: 'emr_export_import', label: 'O3 & Bahmni Export / Import', color: '#059669', newborns: 0, total: 0 },
      { id: 'smartcare_o3', label: 'SmartCare → OpenMRS 3', color: '#f59e0b', newborns: 0, total: 0 },
      { id: 'dhis2_direct', label: 'Offline → Online DHIS2 Sync', color: '#6366f1', newborns: 0, total: 0 },
      { id: 'dhis2_export_import', label: 'DHIS2 Export / Import & NCF', color: '#0284c7', newborns: 0, total: 0 },
    ];
    return methods.map((m) => ({
      label: m.label,
      value: cohortMode === 'newborns' ? Number(m.newborns || 0) : Number(m.total || 0),
      color: m.color,
    }));
  }, [syncAnalytics, cohortMode]);

  const totalSyncedCenter = useMemo(() => {
    if (cohortMode === 'newborns') {
      return Number(syncAnalytics?.totals?.newborns_synced || 0);
    }
    return Number(syncAnalytics?.totals?.total_records_synced || 0);
  }, [syncAnalytics, cohortMode]);

  return (
    <div className="space-y-6 w-full">
      {/* 1. Shared PageHeader with Breadcrumb, Title, and Primary Actions */}
      <PageHeader
        title={t('dashboard.title', 'Dashboard')}
        breadcrumbs={[{ label: t('nav.overview', 'Overview'), to: '/' }]}
        actions={
          <>
            {/* Refresh Control with Relative Time indicator */}
            <Tooltip content="Refresh telemetry now">
              <button
                type="button"
                onClick={handleRefreshAll}
                disabled={loadingStats || connLoading}
                className="inline-flex items-center gap-2 px-3.5 py-2 rounded-lg text-sm font-semibold border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 hover:bg-slate-50 dark:hover:bg-slate-750 text-slate-700 dark:text-slate-200 shadow-2xs transition-colors cursor-pointer"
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

            {/* Primary Action Button: Test All Connections */}
            <Button
              variant="primary"
              onClick={testAll}
              loading={testingAll}
              icon={<Play className="w-4 h-4 fill-current" />}
              size="md"
              className="shadow-xs"
            >
              {testingAll ? t('dashboard.testing', 'Testing Endpoints...') : t('dashboard.testAll', 'Test all connections')}
            </Button>
          </>
        }
      />

      {/* 2. KPI Cards Row (4 Columns in Responsive Grid) */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 sm:gap-5">
        {/* KPI 1: Total Executions */}
        <KpiCard
          title={t('dashboard.totalExecutions', 'Total Executions')}
          value={totalJobsCount}
          icon={<Activity className="w-4 h-4" />}
          variant="slate"
          loading={loadingStats}
        />

        {/* KPI 2: Successful Executions with % Rate inline */}
        <KpiCard
          title={t('dashboard.successful', 'Successful')}
          value={completedJobsCount}
          subtext={`${successRate}%`}
          icon={<CheckCircle2 className="w-4 h-4" />}
          variant="emerald"
          loading={loadingStats}
        />

        {/* KPI 3: Active Workers in Running Threadpool */}
        <KpiCard
          title={t('dashboard.activeWorkers', 'Active Workers')}
          value={runningJobsCount}
          icon={<RefreshCw className={`w-4 h-4 ${runningJobsCount > 0 ? 'animate-spin' : ''}`} />}
          variant="teal"
          loading={loadingStats}
          badge={
            runningJobsCount > 0 ? (
              <span className="inline-flex items-center gap-1 text-[11px] font-sans px-1.5 py-0.2 rounded-full bg-teal-100 dark:bg-teal-950 text-teal-700 dark:text-teal-300 font-bold border border-teal-200 dark:border-teal-800">
                RUNNING
              </span>
            ) : null
          }
        />

        {/* KPI 4: Configured Servers (5/7 with semantic status colors per Section C) */}
        <KpiCard
          title={t('dashboard.configuredServers', 'Configured Servers')}
          value={`${summary.connectedCount}/${summary.totalCount}`}
          icon={<Server className="w-4 h-4" />}
          variant={summary.overallHealth === 'operational' ? 'emerald' : summary.overallHealth === 'degraded' ? 'amber' : 'rose'}
          loading={connLoading}
        />
      </div>

      {/* 3. Attention Needed Strip (Single-line summary bar) */}
      <AttentionNeeded
        offlineServers={summary.offlineSystems}
        failedJobs={failedJobsList}
        onTestServer={testSingle}
      />

      {/* 3b. Synced Newborns & Patients by Source Pathway & Method */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 lg:gap-6">
        <div className="lg:col-span-7">
          <HorizontalBreakdownChart
            title={
              cohortMode === 'newborns'
                ? t('dashboard.pathwayTitleNewborns', 'Newborns Synced by Pipeline & Method')
                : t('dashboard.pathwayTitleAll', 'Newborns & Patients Synced by Pipeline & Method')
            }
            subtitle={t(
              'dashboard.pathwaySubtitle',
              'OpenMRS 3, Bahmni (Full Sync & Export/Import), SmartCare → O3, Offline → Online DHIS2 & NCF'
            )}
            items={pathwayChartItems}
            valueSuffix={cohortMode === 'newborns' ? ' nb' : ' rec'}
            primaryLegend="Newborns (NICU / NCF / NID)"
            secondaryLegend={cohortMode === 'all' ? 'Maternal / Other Patients' : undefined}
            headerAction={
              <div
                role="group"
                aria-label="Filter synced cohort"
                className="inline-flex rounded-lg p-0.5 bg-slate-100 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-[11px] font-semibold"
              >
                <button
                  type="button"
                  onClick={() => setCohortMode('newborns')}
                  className={`px-2.5 py-1 rounded-md transition-colors cursor-pointer ${
                    cohortMode === 'newborns'
                      ? 'bg-teal-600 text-white shadow-xs'
                      : 'text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white'
                  }`}
                >
                  Newborns
                </button>
                <button
                  type="button"
                  onClick={() => setCohortMode('all')}
                  className={`px-2.5 py-1 rounded-md transition-colors cursor-pointer ${
                    cohortMode === 'all'
                      ? 'bg-teal-600 text-white shadow-xs'
                      : 'text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white'
                  }`}
                >
                  All Patients
                </button>
              </div>
            }
          />
        </div>
        <div className="lg:col-span-5">
          <DonutMetricChart
            title={
              cohortMode === 'newborns'
                ? t('dashboard.methodTitleNewborns', 'Newborns Synced by Transfer Method')
                : t('dashboard.methodTitleAll', 'Synced Records by Transfer Method')
            }
            subtitle={t(
              'dashboard.methodSubtitle',
              'Share across Full Sync, Export/Import, SmartCare Migration & Offline → Online DHIS2'
            )}
            segments={methodDonutSegments}
            centerValue={totalSyncedCenter.toLocaleString()}
            centerLabel={cohortMode === 'newborns' ? 'Newborns' : 'Patients'}
          />
        </div>
      </div>

      {/* 4. Two-Column Operational Layout:
          - Left (7 of 12 columns): Recent Operations Table (8 single-row items)
          - Right (5 of 12 columns): Server Status (single-row tiles with matching header)
      */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 lg:gap-6 items-start">
        {/* Left Column: Recent Operations (7 Columns) */}
        <section aria-label="Recent operations" className="lg:col-span-7 xl:col-span-7">
          <OperationsTable jobs={jobs} limit={8} />
        </section>

        {/* Right Column: Server Status (5 Columns) with identical panel styling */}
        <section aria-label="Server status" className="lg:col-span-5 xl:col-span-5 space-y-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <h2 className="text-base font-semibold text-slate-900 dark:text-slate-100 tracking-tight">
                Server Status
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

          <div className="rounded-xl border border-slate-200/90 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-2xs overflow-hidden divide-y divide-slate-100 dark:divide-slate-800/80">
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
