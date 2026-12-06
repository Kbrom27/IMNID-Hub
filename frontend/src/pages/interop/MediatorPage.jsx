import React, { useState, useEffect, useCallback, useRef, useMemo } from 'react';
import {
  Activity,
  RotateCcw,
  AlertTriangle,
  RefreshCw,
  ExternalLink,
  Clock,
  Play,
  Trash2,
  ShieldCheck,
  Plus,
  Eye,
  Search,
  Download,
} from 'lucide-react';
import {
  PageHeader,
  Card,
  CardHeader,
  CardTitle,
  CardDescription,
  CardContent,
  Button,
  Badge,
  JobPanel,
  ConfirmDialog,
  MetricCard,
  Select,
  TextInput,
  Checkbox,
} from '../../ui';
import { useAuth } from '../../context/AuthContext';
import { useToast } from '../../ui/ToastProvider';
import { useInteropJob } from './useInteropJob';
import EnterpriseGovernancePanels from './EnterpriseGovernancePanels';

/**
 * Interoperability Mediator & Checkpoint Page
 * Live health status, checkpoint inspection, failed record analytics, and resumption.
 */
const MEDIATOR_MODULES = [
  'interop_bahmni',
  'interop_bahmni_export',
  'interop_bahmni_transform',
  'interop_bahmni_import',
  'interop_bahmni_scheduled',
  'interop_o3',
  'interop_o3_export',
  'interop_o3_transform',
  'interop_o3_import',
  'interop_o3_scheduled',
  'interop_resume',
  'interop_mediator',
  'interop',
];

const MediatorPage = () => {
  const { authHeader, isViewer } = useAuth();
  const { showToast } = useToast();
  const [mediatorStatus, setMediatorStatus] = useState(null);
  const [mediatorHealth, setMediatorHealth] = useState('checking');
  const [mediatorMode, setMediatorMode] = useState('embedded');
  const [resumeTarget, setResumeTarget] = useState('dhis2_online');
  const [resumeTargetTouched, setResumeTargetTouched] = useState(false);
  const [pendingResumeKey, setPendingResumeKey] = useState(null);
  const [loadingStatus, setLoadingStatus] = useState(false);
  const [showConfirm, setShowConfirm] = useState(false);
  const [pendingDeleteSched, setPendingDeleteSched] = useState(null);
  const [schedules, setSchedules] = useState([]);
  const [checkpoints, setCheckpoints] = useState([]);
  const [auditLogs, setAuditLogs] = useState([]);
  const [failedSearch, setFailedSearch] = useState('');
  const [failedPage, setFailedPage] = useState(1);

  const refreshAllRef = useRef(null);

  const {
    facilities,
    activeJobId,
    jobState,
    liveLogs,
    isStreaming,
    subscribeToJob,
    cancelActiveJob,
    executeApiJob,
    resetJob,
    isJobDismissed,
  } = useInteropJob({
    autoAttachModules: MEDIATOR_MODULES,
    onJobComplete: () => {
      refreshAllRef.current?.();
    },
  });
  const [newSched, setNewSched] = useState({
    name: 'Nightly Facility Sync',
    system: 'o3',
    extraction_mode: 'auto',
    mapping_mode: 'system',
    facility_name: 'Adama Teaching Hospital',
    visit_type_name: 'Delivery',
    dhis2_target: 'online',
    cron_expr: '0 2 * * *',
    lookback_days: 1,
    dry_run: false,
    use_tracker_api: true,
    incremental: true,
    emit_fhir_bundle: true,
    push_fhir_shr: false,
    enabled: true,
  });

  useEffect(() => {
    if (!facilities || facilities.length === 0) return;
    setNewSched((prev) =>
      facilities.some((f) => f.name === prev.facility_name)
        ? prev
        : { ...prev, facility_name: facilities[0].name }
    );
  }, [facilities]);

  const fetchStatus = useCallback(async ({ silent = false } = {}) => {
    if (!silent) setLoadingStatus(true);
    try {
      const res = await fetch('/api/v1/interop/sync/status', { headers: authHeader() });
      if (res.ok) {
        const data = await res.json();
        setMediatorStatus(data);
        if (data?.active_job && !isJobDismissed(data.active_job.id)) {
          subscribeToJob(data.active_job.id, data.active_job);
        }
      }
    } catch (err) {
      console.error('Failed to fetch status:', err);
    } finally {
      if (!silent) setLoadingStatus(false);
    }
  }, [authHeader, isJobDismissed, subscribeToJob]);

  const checkMediatorHealth = useCallback(async () => {
    try {
      const res = await fetch('/api/connections/test', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeader() },
        body: JSON.stringify({ system: 'mediator' }),
      });
      if (res.ok) {
        const data = await res.json();
        if (data.ok) {
          setMediatorHealth('healthy');
          setMediatorMode(
            data.details?.mode === 'embedded_unified_mediator' ? 'embedded' : 'microservice'
          );
          return;
        }
      }
    } catch {
      // fallback
    }
    try {
      const res2 = await fetch('/api/health');
      if (res2.ok) {
        setMediatorHealth('healthy');
        setMediatorMode('embedded');
      } else {
        setMediatorHealth('unhealthy');
      }
    } catch {
      setMediatorHealth('offline');
    }
  }, [authHeader]);

  const fetchSchedulesAndAudit = useCallback(async () => {
    try {
      const [sRes, aRes, cRes] = await Promise.all([
        fetch('/api/v1/interop/schedules', { headers: authHeader() }),
        fetch('/api/v1/interop/openhim/audit?limit=30', { headers: authHeader() }),
        fetch('/api/v1/interop/checkpoints?limit=20', { headers: authHeader() }),
      ]);
      if (sRes.ok) {
        const sData = await sRes.json();
        setSchedules(sData.schedules || []);
      }
      if (aRes.ok) {
        const aData = await aRes.json();
        setAuditLogs(aData.logs || []);
      }
      if (cRes.ok) {
        const cData = await cRes.json();
        setCheckpoints(cData.checkpoints || []);
      }
    } catch (err) {
      console.error('Failed to load schedules or OpenHIM audit logs:', err);
    }
  }, [authHeader]);

  refreshAllRef.current = () => {
    fetchStatus({ silent: true });
    fetchSchedulesAndAudit();
  };

  const handleCreateSchedule = async () => {
    try {
      const res = await fetch('/api/v1/interop/schedules', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeader() },
        body: JSON.stringify(newSched),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Failed to create schedule');
      showToast('Cron schedule created.', 'success');
      fetchSchedulesAndAudit();
    } catch (err) {
      showToast(err.message, 'error');
    }
  };

  const handleToggleSchedule = async (sched) => {
    try {
      const res = await fetch(`/api/v1/interop/schedules/${sched.id}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json', ...authHeader() },
        body: JSON.stringify({ enabled: !sched.enabled }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || `Failed to update schedule (${res.status})`);
      }
      showToast(sched.enabled ? 'Schedule paused.' : 'Schedule enabled.', 'success');
      fetchSchedulesAndAudit();
    } catch (err) {
      showToast(err.message, 'error');
    }
  };

  const handleRunScheduleNow = async (schedId) => {
    try {
      const res = await fetch(`/api/v1/interop/schedules/${schedId}/run`, {
        method: 'POST',
        headers: authHeader(),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Failed to run schedule');
      showToast(`Dispatched scheduled job ${data.job_id}`, 'success');
      if (data.job_id) {
        subscribeToJob(data.job_id, { action: `Scheduled Sync (${schedId})`, status: 'running', progress: 0 });
      }
      fetchStatus({ silent: true });
      fetchSchedulesAndAudit();
    } catch (err) {
      showToast(err.message, 'error');
    }
  };

  const handleDeleteSchedule = async (schedId) => {
    try {
      const res = await fetch(`/api/v1/interop/schedules/${schedId}`, {
        method: 'DELETE',
        headers: authHeader(),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || `Failed to delete schedule (${res.status})`);
      }
      showToast('Schedule deleted.', 'success');
      setPendingDeleteSched(null);
      fetchSchedulesAndAudit();
    } catch (err) {
      showToast(err.message, 'error');
    }
  };

  useEffect(() => {
    fetchStatus();
    checkMediatorHealth();
    fetchSchedulesAndAudit();
  }, [fetchStatus, checkMediatorHealth, fetchSchedulesAndAudit]);

  const checkpoint = mediatorStatus?.checkpoint;

  // Auto-select DHIS2 target from checkpoint unless operator manually picked one
  useEffect(() => {
    if (resumeTargetTouched || !checkpoint) return;
    if (checkpoint.dhis2_target === 'dhis2_offline' || checkpoint.dhis2_target === 'dhis2_online') {
      setResumeTarget(checkpoint.dhis2_target);
    } else if (checkpoint.dhis2_url) {
      const low = String(checkpoint.dhis2_url).toLowerCase();
      setResumeTarget(
        low.includes('localhost') || low.includes('127.0.0.1') || low.includes('host.docker.internal')
          ? 'dhis2_offline'
          : 'dhis2_online'
      );
    }
  }, [checkpoint, resumeTargetTouched]);

  const activeSyncJob = mediatorStatus?.active_job || (isStreaming ? jobState : null);
  const isLiveSyncing = Boolean(
    isStreaming || mediatorStatus?.is_syncing || checkpoint?.status === 'in_progress'
  );
  const recentJobs = mediatorStatus?.recent_jobs || [];

  // Live auto-refresh: poll every 3s while syncing, every 6s while idle to auto-attach new jobs
  useEffect(() => {
    const intervalMs = isLiveSyncing ? 3000 : 6000;
    const timer = setInterval(() => {
      fetchStatus({ silent: true });
      if (isLiveSyncing) {
        fetchSchedulesAndAudit();
      }
    }, intervalMs);
    return () => clearInterval(timer);
  }, [isLiveSyncing, fetchStatus, fetchSchedulesAndAudit]);

  const handleResumeSync = () => {
    setShowConfirm(false);
    executeApiJob('/api/v1/interop/sync/resume', {
      dhis2_target: resumeTarget,
      ...(pendingResumeKey ? { checkpoint_key: pendingResumeKey } : {}),
    });
    setPendingResumeKey(null);
  };

  const filteredFailedRecords = useMemo(() => {
    const raw = mediatorStatus?.failed_records_detail || [];
    const q = failedSearch.trim().toLowerCase();
    if (!q) return raw;
    return raw.filter((issue) =>
      Object.values(issue || {}).some((v) => String(v || '').toLowerCase().includes(q))
    );
  }, [mediatorStatus?.failed_records_detail, failedSearch]);

  const FAILED_PAGE_SIZE = 25;
  const failedTotalPages = Math.max(1, Math.ceil(filteredFailedRecords.length / FAILED_PAGE_SIZE));
  const safeFailedPage = Math.min(failedPage, failedTotalPages);
  const pagedFailedRecords = useMemo(() => {
    const start = (safeFailedPage - 1) * FAILED_PAGE_SIZE;
    return filteredFailedRecords.slice(start, start + FAILED_PAGE_SIZE);
  }, [filteredFailedRecords, safeFailedPage]);

  const handleExportFailedCsv = () => {
    if (!filteredFailedRecords.length) return;
    const cols = ['record_id', 'patient', 'stage', 'field_name', 'value', 'reason'];
    const esc = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`;
    const lines = [
      cols.join(','),
      ...filteredFailedRecords.map((r) => cols.map((c) => esc(r[c])).join(',')),
    ];
    const blob = new Blob([lines.join('\n')], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'imnid_failed_import_records.csv';
    a.click();
    URL.revokeObjectURL(url);
  };

  const liveProgressPct =
    jobState?.progress !== undefined && isStreaming
      ? jobState.progress
      : activeSyncJob?.progress ?? checkpoint?.live_progress;
  const liveMessage =
    (isStreaming && jobState?.message) ||
    activeSyncJob?.message ||
    checkpoint?.live_message ||
    checkpoint?.message ||
    checkpoint?.error;
  const swaggerUrl = mediatorMode === 'embedded' ? '/docs' : 'http://localhost:8000/docs';

  return (
    <div className="space-y-6 w-full">
      <PageHeader
        title="Mediator & Checkpoint Control"
        breadcrumbs={[
          { label: 'Interoperability', href: '/interop' },
          { label: 'Mediator' },
        ]}
      />

      {/* Metrics Row */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <MetricCard
          title="Mediator Service Health"
          value={mediatorHealth.toUpperCase()}
          subtitle={mediatorMode === 'embedded' ? 'Embedded Unified Mediator' : 'Microservice Port 8000'}
          badge={{
            text: mediatorHealth === 'healthy' ? 'Active' : 'Offline',
            variant: mediatorHealth === 'healthy' ? 'success' : 'danger',
          }}
          icon={<Activity className="w-5 h-5" />}
        />

        <MetricCard
          title={isLiveSyncing ? 'Live Active Sync' : 'Last Checkpoint Facility'}
          value={checkpoint?.facility_name || activeSyncJob?.action || 'None'}
          subtitle={
            isLiveSyncing
              ? `${checkpoint?.system || 'Interoperability'} • ${liveProgressPct ?? 0}%`
              : checkpoint?.system
              ? `System: ${checkpoint.system}`
              : 'No sync recorded'
          }
          badge={{
            text: isLiveSyncing ? 'SYNCING LIVE' : checkpoint?.status || 'NO SYNC',
            variant: isLiveSyncing
              ? 'info'
              : checkpoint?.status === 'completed'
              ? 'success'
              : 'warning',
          }}
        />

        <MetricCard
          title="Failed Records"
          value={mediatorStatus?.failed_records_count || 0}
          subtitle={
            isLiveSyncing && (jobState?.success_count || activeSyncJob?.success_count)
              ? `Live synced: ${jobState?.success_count ?? activeSyncJob?.success_count ?? 0} • Extracted: ${checkpoint?.patients_extracted || 0}`
              : `Extracted: ${checkpoint?.patients_extracted || 0} patients`
          }
          badge={{
            text: isLiveSyncing ? 'In Progress' : checkpoint?.can_resume ? 'Resumable' : 'Clean',
            variant: isLiveSyncing ? 'info' : checkpoint?.can_resume ? 'warning' : 'neutral',
          }}
        />
      </div>

      {/* Live / Selected Sync Job Progress & SSE Log Stream */}
      <JobPanel
        jobId={activeJobId}
        jobState={jobState}
        logs={liveLogs}
        isStreaming={isStreaming}
        onCancel={isViewer ? undefined : cancelActiveJob}
        onReset={resetJob}
        autoSaveOnComplete={false}
        title={
          jobState?.action ||
          activeSyncJob?.action ||
          (isStreaming ? 'Live Synchronization Progress' : 'Sync Job Execution Details')
        }
      />

      {/* Actions & Resumption Card */}
      <Card>
        <CardHeader className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <CardTitle className="flex items-center gap-2">
              <span>Live Sync Monitor &amp; Checkpoint Resumption</span>
              {isLiveSyncing && (
                <Badge variant="info" dot>
                  Live
                </Badge>
              )}
            </CardTitle>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <a
              href={swaggerUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-750 transition-colors shadow-xs"
            >
              <ExternalLink className="w-3.5 h-3.5 text-teal-600 dark:text-teal-400" />
              Open API Docs (Swagger)
            </a>
            <Button
              variant="secondary"
              size="sm"
              icon={<RefreshCw className={`w-3.5 h-3.5 ${loadingStatus ? 'animate-spin' : ''}`} />}
              onClick={() => {
                fetchStatus();
                fetchSchedulesAndAudit();
              }}
              disabled={loadingStatus}
            >
              Refresh Status
            </Button>
            <select
              aria-label="Resume DHIS2 target"
              value={resumeTarget}
              disabled={isLiveSyncing || isViewer}
              onChange={(e) => {
                setResumeTargetTouched(true);
                setResumeTarget(e.target.value);
              }}
              className="px-2.5 py-1.5 text-xs font-medium rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-200 focus:outline-none focus:ring-1 focus:ring-teal-500"
            >
              <option value="dhis2_online">Target: DHIS2 Online</option>
              <option value="dhis2_offline">Target: DHIS2 Offline</option>
            </select>
            <Button
              variant="primary"
              size="sm"
              icon={<RotateCcw className="w-3.5 h-3.5" />}
              disabled={!checkpoint?.can_resume || isLiveSyncing || isViewer}
              onClick={() => setShowConfirm(true)}
            >
              Resume Interrupted Sync
            </Button>
          </div>
        </CardHeader>

        <CardContent className="space-y-4 pt-4 border-t border-slate-100 dark:border-slate-800">
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 p-3.5 bg-slate-50/80 dark:bg-slate-800/40 rounded-lg border border-slate-200/60 dark:border-slate-700/60 text-xs">
            <div>
              <span className="text-slate-500 dark:text-slate-400 block text-[11px]">Sync Status</span>
              <span className="font-semibold text-slate-800 dark:text-slate-200 capitalize">
                {isLiveSyncing
                  ? `Running (${liveProgressPct ?? 0}%)`
                  : checkpoint?.status?.replace(/_/g, ' ') || 'No Active Sync'}
              </span>
            </div>
            <div>
              <span className="text-slate-500 dark:text-slate-400 block text-[11px]">Source System</span>
              <span className="font-semibold text-slate-800 dark:text-slate-200">{checkpoint?.system || 'None'}</span>
            </div>
            <div>
              <span className="text-slate-500 dark:text-slate-400 block text-[11px]">Visit Type / Program</span>
              <span className="font-semibold text-slate-800 dark:text-slate-200">{checkpoint?.visit_type || checkpoint?.program || 'N/A'}</span>
            </div>
            <div>
              <span className="text-slate-500 dark:text-slate-400 block text-[11px]">Last Updated</span>
              <span className="font-semibold text-slate-800 dark:text-slate-200">
                {checkpoint?.updated_at ? new Date(checkpoint.updated_at).toLocaleTimeString() : 'N/A'}
              </span>
            </div>
          </div>

          {liveMessage && (
            <div className="text-xs text-slate-600 dark:text-slate-400 bg-slate-100/60 dark:bg-slate-800/60 p-2.5 rounded border border-slate-200/60 dark:border-slate-700/60">
              <span className="font-semibold text-slate-700 dark:text-slate-300">
                {isLiveSyncing ? 'Live Activity: ' : 'Checkpoint Details: '}
              </span>
              {liveMessage}
            </div>
          )}

          {recentJobs.length > 0 && (
            <div className="space-y-2 pt-1">
              <h4 className="text-xs font-bold text-slate-700 dark:text-slate-300 uppercase tracking-wider">
                Recent Interoperability Jobs
              </h4>
              <div className="border border-slate-200 dark:border-slate-800 rounded-lg overflow-x-auto max-h-[240px]">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 dark:bg-slate-800 border-b border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-400 uppercase text-[10px]">
                    <tr>
                      <th className="p-2.5">Job</th>
                      <th className="p-2.5">Status</th>
                      <th className="p-2.5">Progress</th>
                      <th className="p-2.5">Message</th>
                      <th className="p-2.5 text-right">Monitor</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {recentJobs.slice(0, 6).map((j) => {
                      const isThisRunning = j.status === 'running' || j.status === 'pending';
                      const isWatching = activeJobId === j.id;
                      return (
                        <tr key={j.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                          <td className="p-2.5 font-medium text-slate-800 dark:text-slate-200">
                            <div>{j.action || j.module}</div>
                            <div className="text-[10px] font-mono text-slate-400">{j.id}</div>
                          </td>
                          <td className="p-2.5">
                            <Badge
                              variant={
                                isThisRunning
                                  ? 'info'
                                  : j.status === 'completed'
                                  ? 'success'
                                  : j.status === 'failed'
                                  ? 'danger'
                                  : 'neutral'
                              }
                              dot={isThisRunning}
                            >
                              {j.status}
                            </Badge>
                          </td>
                          <td className="p-2.5 font-mono text-slate-600 dark:text-slate-400">
                            {j.progress ?? 0}%
                          </td>
                          <td className="p-2.5 text-slate-600 dark:text-slate-400 max-w-[260px] truncate">
                            {j.message || '—'}
                          </td>
                          <td className="p-2.5 text-right">
                            <Button
                              size="sm"
                              variant={isWatching ? 'primary' : 'secondary'}
                              icon={<Eye className="w-3 h-3" />}
                              onClick={() => subscribeToJob(j.id, j)}
                            >
                              {isWatching ? (isThisRunning ? 'Watching' : 'Viewing') : isThisRunning ? 'Watch Live' : 'View Logs'}
                            </Button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {checkpoints.length > 0 && (
            <div className="space-y-2 pt-1">
              <h4 className="text-xs font-bold text-slate-700 dark:text-slate-300 uppercase tracking-wider">
                Saved Per-Job Checkpoints ({checkpoints.length})
              </h4>
              <div className="border border-slate-200 dark:border-slate-800 rounded-lg overflow-x-auto max-h-[200px]">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 dark:bg-slate-800 border-b border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-400 uppercase text-[10px]">
                    <tr>
                      <th className="p-2">Key / Job</th>
                      <th className="p-2">Facility / Visit</th>
                      <th className="p-2">Status</th>
                      <th className="p-2">Updated</th>
                      {!isViewer && <th className="p-2 text-right">Resume</th>}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {checkpoints.slice(0, 8).map((c) => {
                      const d = c.data || c;
                      const ck = c.checkpoint_key || d.job_id;
                      return (
                        <tr key={ck} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                          <td className="p-2 font-mono text-[11px]">{ck}</td>
                          <td className="p-2">
                            {d.facility_name || d.facility_code || '—'} {d.visit_type ? `• ${d.visit_type}` : ''}
                          </td>
                          <td className="p-2">
                            <Badge variant={d.can_resume ? 'warning' : d.status === 'completed' ? 'success' : 'neutral'}>
                              {d.status || 'saved'}
                            </Badge>
                          </td>
                          <td className="p-2 text-slate-500">
                            {c.updated_at || d.updated_at ? new Date(c.updated_at || d.updated_at).toLocaleString() : '—'}
                          </td>
                          {!isViewer && (
                            <td className="p-2 text-right">
                              <Button
                                size="sm"
                                variant="secondary"
                                icon={<RotateCcw className="w-3 h-3" />}
                                disabled={!d.can_resume || isLiveSyncing}
                                onClick={() => {
                                  setPendingResumeKey(ck);
                                  setShowConfirm(true);
                                }}
                              >
                                Resume
                              </Button>
                            </td>
                          )}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {mediatorStatus?.failed_records_detail?.length > 0 && (
            <div className="space-y-3 pt-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h4 className="text-xs font-bold text-slate-800 dark:text-slate-200 uppercase tracking-wider flex items-center gap-2">
                  <AlertTriangle className="w-4 h-4 text-amber-500" />
                  Failed Import Records Breakdown ({mediatorStatus.failed_records_count || mediatorStatus.failed_records_detail.length} total
                  {mediatorStatus.failed_records_truncated ? `, showing first ${mediatorStatus.failed_records_detail.length}` : ''})
                </h4>
                <div className="flex items-center gap-2">
                  <div className="relative">
                    <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-2" />
                    <input
                      type="text"
                      aria-label="Filter failed import records"
                      value={failedSearch}
                      onChange={(e) => {
                        setFailedSearch(e.target.value);
                        setFailedPage(1);
                      }}
                      placeholder="Filter issues..."
                      className="pl-7 pr-2.5 py-1 text-xs rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900"
                    />
                  </div>
                  <Button size="sm" variant="secondary" icon={<Download className="w-3 h-3" />} onClick={handleExportFailedCsv}>
                    CSV
                  </Button>
                </div>
              </div>

              <div className="border border-slate-200 dark:border-slate-800 rounded-lg overflow-x-auto max-h-[360px]">
                <table className="w-full text-left text-xs font-mono">
                  <thead className="bg-slate-50 dark:bg-slate-800 border-b border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-400 uppercase text-[10px] tracking-wider sticky top-0">
                    <tr>
                      <th className="p-3">Record ID</th>
                      <th className="p-3">Patient</th>
                      <th className="p-3">Stage</th>
                      <th className="p-3">Field Name</th>
                      <th className="p-3">Value</th>
                      <th className="p-3">Reason</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {pagedFailedRecords.map((issue, idx) => (
                      <tr key={idx} className="hover:bg-slate-50/80 dark:hover:bg-slate-800/40">
                        <td className="p-2.5 font-bold text-slate-800 dark:text-slate-200">{issue.record_id}</td>
                        <td className="p-2.5 text-slate-600 dark:text-slate-400">{issue.patient}</td>
                        <td className="p-2.5 text-slate-600 dark:text-slate-400">{issue.stage}</td>
                        <td className="p-2.5 text-slate-600 dark:text-slate-400">{issue.field_name}</td>
                        <td className="p-2.5 text-amber-700 dark:text-amber-400 bg-amber-50/40 dark:bg-amber-950/20">{issue.value}</td>
                        <td className="p-2.5 text-rose-600 dark:text-rose-400 font-sans">{issue.reason}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {failedTotalPages > 1 && (
                <div className="flex items-center justify-between text-xs text-slate-500">
                  <span>
                    Page {safeFailedPage} of {failedTotalPages} ({filteredFailedRecords.length} matching entries)
                  </span>
                  <div className="flex gap-1.5">
                    <Button size="sm" variant="secondary" disabled={safeFailedPage <= 1} onClick={() => setFailedPage((p) => Math.max(1, p - 1))}>
                      Previous
                    </Button>
                    <Button size="sm" variant="secondary" disabled={safeFailedPage >= failedTotalPages} onClick={() => setFailedPage((p) => Math.min(failedTotalPages, p + 1))}>
                      Next
                    </Button>
                  </div>
                </div>
              )}
            </div>
          )}
        </CardContent>
      </Card>

      {/* Scheduled Cron Synchronization Card */}
      <Card>
        <CardHeader className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div>
            <CardTitle className="flex items-center gap-2">
              <Clock className="w-4 h-4 text-teal-600 dark:text-teal-400" />
              Scheduled Cron Synchronizations
            </CardTitle>
            <CardDescription>
              Automated recurring syncs across Bahmni (OpenMRS 2.x) and OpenMRS 3.x (FHIR R4 / REST v1) into DHIS2 2.41 Tracker.
            </CardDescription>
          </div>
          <Button variant="secondary" size="sm" onClick={fetchSchedulesAndAudit}>
            Refresh
          </Button>
        </CardHeader>
        <CardContent className="space-y-4">
          {!isViewer && (
            <div className="grid grid-cols-1 md:grid-cols-4 gap-3 p-3.5 bg-slate-50 dark:bg-slate-800/40 rounded-xl border border-slate-200/70 dark:border-slate-700/70">
              <TextInput
                label="Schedule Name"
                value={newSched.name}
                onChange={(e) => setNewSched({ ...newSched, name: e.target.value })}
              />
              <Select
                label="EMR Generation"
                value={newSched.system}
                onChange={(e) => setNewSched({ ...newSched, system: e.target.value })}
                options={[
                  { value: 'bahmni', label: 'Bahmni (OpenMRS 2.x)' },
                  { value: 'o3', label: 'OpenMRS 3.x (FHIR R4 / REST)' },
                ]}
              />
              <Select
                label="Facility"
                value={newSched.facility_name}
                onChange={(e) => setNewSched({ ...newSched, facility_name: e.target.value })}
                options={(facilities || []).map((f) => ({ value: f.name, label: `${f.name} (${f.code})` }))}
              />
              <TextInput
                label="Visit Type"
                value={newSched.visit_type_name}
                onChange={(e) => setNewSched({ ...newSched, visit_type_name: e.target.value })}
              />
              <TextInput
                label="Cron Expression (5-field)"
                value={newSched.cron_expr}
                onChange={(e) => setNewSched({ ...newSched, cron_expr: e.target.value })}
                placeholder="0 2 * * *"
              />
              <TextInput
                label="Lookback Days"
                type="number"
                min={0}
                max={365}
                value={String(newSched.lookback_days)}
                onChange={(e) => setNewSched({ ...newSched, lookback_days: Math.max(0, Number(e.target.value) || 0) })}
              />
              <Select
                label="DHIS2 Target"
                value={newSched.dhis2_target}
                onChange={(e) => setNewSched({ ...newSched, dhis2_target: e.target.value })}
                options={[
                  { value: 'online', label: 'Online DHIS2 (Central)' },
                  { value: 'offline', label: 'Offline DHIS2 (Local)' },
                ]}
              />
              {newSched.system === 'o3' ? (
                <Select
                  label="O3 Extraction Mode"
                  value={newSched.extraction_mode}
                  onChange={(e) => setNewSched({ ...newSched, extraction_mode: e.target.value })}
                  options={[
                    { value: 'auto', label: 'Auto (FHIR R4 + REST)' },
                    { value: 'fhir', label: 'FHIR R4 Only' },
                    { value: 'rest', label: 'REST v1 Only' },
                  ]}
                />
              ) : (
                <Select
                  label="Bahmni Mapping Mode"
                  value={newSched.mapping_mode}
                  onChange={(e) => setNewSched({ ...newSched, mapping_mode: e.target.value })}
                  options={[
                    { value: 'system', label: 'System Mapping (Resources/Bahmni)' },
                    { value: 'upload', label: 'Default / Custom Mapping' },
                  ]}
                />
              )}
              <div className="md:col-span-3 flex flex-wrap items-center gap-4 pt-1">
                <Checkbox
                  label="Incremental Delta"
                  checked={Boolean(newSched.incremental)}
                  onChange={(e) => setNewSched({ ...newSched, incremental: e.target.checked })}
                />
                <Checkbox
                  label="Emit FHIR R4 Bundle"
                  checked={Boolean(newSched.emit_fhir_bundle)}
                  onChange={(e) =>
                    setNewSched({
                      ...newSched,
                      emit_fhir_bundle: e.target.checked,
                      push_fhir_shr: e.target.checked ? newSched.push_fhir_shr : false,
                    })
                  }
                />
                <Checkbox
                  label="Push to FHIR SHR"
                  checked={Boolean(newSched.push_fhir_shr)}
                  onChange={(e) =>
                    setNewSched({
                      ...newSched,
                      push_fhir_shr: e.target.checked,
                      emit_fhir_bundle: e.target.checked ? true : newSched.emit_fhir_bundle,
                    })
                  }
                />
                <Checkbox
                  label="Dry-Run Only"
                  checked={newSched.dry_run}
                  onChange={(e) => setNewSched({ ...newSched, dry_run: e.target.checked })}
                />
              </div>
              <div className="flex items-end justify-end">
                <Button variant="primary" size="sm" icon={<Plus className="w-3.5 h-3.5" />} onClick={handleCreateSchedule}>
                  Add Schedule
                </Button>
              </div>
            </div>
          )}

          <div className="border border-slate-200 dark:border-slate-800 rounded-lg overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 dark:bg-slate-800 border-b border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-400 uppercase text-[10px]">
                <tr>
                  <th className="p-2.5">Name</th>
                  <th className="p-2.5">System</th>
                  <th className="p-2.5">Facility / Visit</th>
                  <th className="p-2.5">Cron</th>
                  <th className="p-2.5">Status</th>
                  <th className="p-2.5 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {schedules.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="p-4 text-center text-slate-500">
                      No cron schedules configured yet.
                    </td>
                  </tr>
                ) : (
                  schedules.map((s) => (
                    <tr key={s.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                      <td className="p-2.5 font-semibold text-slate-800 dark:text-slate-200">{s.name}</td>
                      <td className="p-2.5 uppercase font-mono text-[11px]">{s.system}</td>
                      <td className="p-2.5 text-slate-600 dark:text-slate-400">
                        {s.facility_name} — {s.visit_type_name}
                      </td>
                      <td className="p-2.5 font-mono text-teal-700 dark:text-teal-400">{s.cron_expr}</td>
                      <td className="p-2.5">
                        <Badge variant={s.enabled ? 'success' : 'neutral'}>
                          {s.enabled ? 'Active' : 'Paused'}
                        </Badge>
                      </td>
                      <td className="p-2.5 text-right space-x-2">
                        {!isViewer && (
                          <>
                            <Button variant="secondary" size="sm" onClick={() => handleToggleSchedule(s)}>
                              {s.enabled ? 'Pause' : 'Enable'}
                            </Button>
                            <Button variant="primary" size="sm" icon={<Play className="w-3 h-3" />} onClick={() => handleRunScheduleNow(s.id)}>
                              Run Now
                            </Button>
                            <Button variant="secondary" size="sm" icon={<Trash2 className="w-3 h-3" />} onClick={() => setPendingDeleteSched(s)} />
                          </>
                        )}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </CardContent>
      </Card>

      {/* National eHIE & Enterprise Standards Control Center */}
      <EnterpriseGovernancePanels />

      {/* OpenHIM Channel Transaction Audit Trail */}
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <ShieldCheck className="w-4 h-4 text-teal-600 dark:text-teal-400" />
            OpenHIM Channel Transaction Audit Trail
          </CardTitle>
          <CardDescription>
            Immutable audit log capturing OpenHIM transaction IDs, authenticated actors/roles, HTTP status, and latency.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <div className="border border-slate-200 dark:border-slate-800 rounded-lg overflow-x-auto max-h-[280px]">
            <table className="w-full text-left text-xs font-mono">
              <thead className="bg-slate-50 dark:bg-slate-800 border-b border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-400 uppercase text-[10px] sticky top-0">
                <tr>
                  <th className="p-2.5">Time</th>
                  <th className="p-2.5">Tx ID</th>
                  <th className="p-2.5">Client / Actor</th>
                  <th className="p-2.5">Request</th>
                  <th className="p-2.5">Status</th>
                  <th className="p-2.5">Latency</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {auditLogs.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="p-4 text-center text-slate-500 font-sans">
                      No OpenHIM transactions recorded yet.
                    </td>
                  </tr>
                ) : (
                  auditLogs.map((log) => (
                    <tr key={log.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                      <td className="p-2 text-slate-500">{new Date(log.created_at).toLocaleTimeString()}</td>
                      <td className="p-2 text-slate-700 dark:text-slate-300">{String(log.transaction_id || '').slice(0, 12)}</td>
                      <td className="p-2 text-slate-600 dark:text-slate-400">
                        {log.actor || log.client_id} {log.role ? `(${log.role})` : ''}
                      </td>
                      <td className="p-2 text-slate-800 dark:text-slate-200">
                        {log.method} {log.path}
                      </td>
                      <td className="p-2">
                        <Badge variant={log.status_code < 400 ? 'success' : 'danger'}>{log.status_code}</Badge>
                      </td>
                      <td className="p-2 text-slate-500">{log.duration_ms} ms</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </CardContent>
      </Card>

      <ConfirmDialog
        open={showConfirm}
        targetSystem={resumeTarget}
        title="Resume Interrupted Sync?"
        message={`Resuming sync will re-attempt importing failed and pending records from ${
          pendingResumeKey ? `checkpoint ${pendingResumeKey}` : 'the last transformed checkpoint'
        } into ${resumeTarget === 'dhis2_offline' ? 'DHIS2 Offline' : 'DHIS2 Online'} Tracker.`}
        confirmText="Resume Sync"
        onConfirm={handleResumeSync}
        onCancel={() => {
          setShowConfirm(false);
          setPendingResumeKey(null);
        }}
      />

      <ConfirmDialog
        open={Boolean(pendingDeleteSched)}
        title="Delete Cron Schedule?"
        message={`Permanently delete scheduled sync "${pendingDeleteSched?.name || ''}" (${pendingDeleteSched?.cron_expr || ''})?`}
        confirmText="Delete Schedule"
        onConfirm={() => pendingDeleteSched && handleDeleteSchedule(pendingDeleteSched.id)}
        onCancel={() => setPendingDeleteSched(null)}
      />
    </div>
  );
};

export default MediatorPage;
