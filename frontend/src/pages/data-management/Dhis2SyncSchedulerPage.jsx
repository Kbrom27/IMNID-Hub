import React, { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import { Link } from 'react-router-dom';
import {
  Clock,
  Play,
  Trash2,
  Plus,
  RefreshCw,
  Calendar,
  CheckCircle2,
  PauseCircle,
  ArrowRightLeft,
  Edit3,
  X,
  Search,
  CheckSquare,
  Square,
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
import { useDataManagementJob } from './useDataManagementJob';
import { extractErrorMessage } from '../../utils/errors';

const DEFAULT_PROGRAMS = [
  { id: 'pLk3Ht2XMKl', name: 'Newborn Inpatient Data' },
  { id: 'aLoraiFNkng', name: 'Maternal Inpatient Data' },
  { id: 'QYJKpoUeg9F', name: 'Neonatal Care Form' },
];

const CRON_PRESETS = [
  { value: '0 2 * * *', label: 'Daily at 02:00 AM', desc: 'Runs every night at 02:00' },
  { value: '0 23 * * *', label: 'Daily at 11:00 PM', desc: 'Runs every night at 23:00' },
  { value: '0 */6 * * *', label: 'Every 6 Hours', desc: 'Runs at 00:00, 06:00, 12:00, 18:00' },
  { value: '0 */12 * * *', label: 'Every 12 Hours', desc: 'Runs at 00:00 and 12:00' },
  { value: '@hourly', label: 'Every Hour (@hourly)', desc: 'Runs at minute 0 of every hour' },
  { value: '0 2 * * 0', label: 'Weekly (Sunday 02:00 AM)', desc: 'Runs every Sunday at 02:00' },
  { value: 'custom', label: 'Custom 5-field Cron', desc: 'Enter any standard 5-field cron expression' },
];

const describeCron = (expr) => {
  const cleaned = (expr || '').trim();
  const preset = CRON_PRESETS.find((p) => p.value !== 'custom' && p.value === cleaned);
  if (preset) return preset.desc;
  if (cleaned === '@daily' || cleaned === '@midnight') return 'Runs once daily at 00:00';
  if (cleaned === '@weekly') return 'Runs weekly on Sunday at 00:00';
  if (cleaned === '@monthly') return 'Runs on the 1st of every month at 00:00';
  return 'Custom cron schedule (minute hour day month weekday)';
};

const defaultForm = () => ({
  name: 'Nightly Offline → Online DHIS2 Sync',
  direction: 'offline_to_online',
  program_ids: ['pLk3Ht2XMKl', 'aLoraiFNkng', 'QYJKpoUeg9F'],
  org_unit_id: 'ALL',
  org_unit_name: 'All Accessible Units',
  cron_expr: '0 2 * * *',
  date_window_mode: 'lookback',
  lookback_days: 7,
  dry_run: false,
  enabled: true,
});

const Dhis2SyncSchedulerPage = () => {
  const { user } = useAuth();
  const isViewer = user?.role === 'viewer';
  const { showToast } = useToast();
  const {
    authHeader,
    vaultConns,
    activeJobId,
    jobState,
    liveLogs,
    isStreaming,
    subscribeToJob,
    cancelActiveJob,
    resetJob,
  } = useDataManagementJob();

  const [schedules, setSchedules] = useState([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [editingId, setEditingId] = useState(null);
  const [pendingDeleteSched, setPendingDeleteSched] = useState(null);
  const [cronPreset, setCronPreset] = useState('0 2 * * *');
  const [form, setForm] = useState(defaultForm);

  const [programs, setPrograms] = useState(DEFAULT_PROGRAMS);
  const [orgUnits, setOrgUnits] = useState([]);
  const [orgSearchQuery, setOrgSearchQuery] = useState('');
  const [loadingMetadata, setLoadingMetadata] = useState(false);

  const refreshRef = useRef(null);

  const fetchSchedules = useCallback(async ({ silent = false } = {}) => {
    if (!silent) setLoading(true);
    try {
      const res = await fetch('/api/data-management/dhis2-sync/schedules', { headers: authHeader() });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(extractErrorMessage(err, `Failed to load DHIS2 schedules (${res.status})`));
      }
      const data = await res.json();
      setSchedules(data.schedules || []);
    } catch (err) {
      if (!silent) showToast(err.message || 'Could not load DHIS2 sync schedules', 'error');
    } finally {
      if (!silent) setLoading(false);
    }
  }, [authHeader, showToast]);

  refreshRef.current = () => fetchSchedules({ silent: true });

  useEffect(() => {
    fetchSchedules();
  }, [fetchSchedules]);

  useEffect(() => {
    if (jobState?.status === 'completed' || jobState?.status === 'failed' || jobState?.status === 'canceled') {
      refreshRef.current?.();
    }
  }, [jobState?.status]);

  const sourceSystemKey = form.direction === 'online_to_offline' ? 'dhis2_online' : 'dhis2_offline';

  const fetchSourceMetadata = useCallback(async (sysKey) => {
    setLoadingMetadata(true);
    try {
      const [pRes, ouRes] = await Promise.all([
        fetch(`/api/data-management/dhis2/programs?system=${sysKey}`, { headers: authHeader() }),
        fetch(`/api/data-management/dhis2/org-units?system=${sysKey}`, { headers: authHeader() }),
      ]);
      if (pRes.ok) {
        const pData = await pRes.json();
        if (pData.ok && Array.isArray(pData.programs) && pData.programs.length > 0) {
          setPrograms(pData.programs);
        } else {
          setPrograms(DEFAULT_PROGRAMS);
        }
      }
      if (ouRes.ok) {
        const ouData = await ouRes.json();
        setOrgUnits(ouData.ok && Array.isArray(ouData.org_units) ? ouData.org_units : []);
      }
    } catch {
      setPrograms(DEFAULT_PROGRAMS);
    } finally {
      setLoadingMetadata(false);
    }
  }, [authHeader]);

  useEffect(() => {
    fetchSourceMetadata(sourceSystemKey);
  }, [sourceSystemKey, fetchSourceMetadata]);

  const orgScope = form.org_unit_id === 'ALL' ? 'ALL' : 'SPECIFIC';

  const filteredOrgUnits = useMemo(() => {
    if (!orgSearchQuery.trim()) return orgUnits;
    const q = orgSearchQuery.toLowerCase().trim();
    return orgUnits.filter((ou) => {
      const name = (ou.name || ou.displayName || ou.display || '').toLowerCase();
      const id = (ou.id || '').toLowerCase();
      return name.includes(q) || id.includes(q);
    });
  }, [orgUnits, orgSearchQuery]);

  const handlePresetChange = (val) => {
    setCronPreset(val);
    if (val !== 'custom') {
      setForm((prev) => ({ ...prev, cron_expr: val }));
    }
  };

  const resetForm = () => {
    setEditingId(null);
    setCronPreset('0 2 * * *');
    setOrgSearchQuery('');
    setForm(defaultForm());
  };

  const handleStartEdit = (sched) => {
    setEditingId(sched.id);
    const matchedPreset = CRON_PRESETS.find((p) => p.value !== 'custom' && p.value === sched.cron_expr);
    setCronPreset(matchedPreset ? matchedPreset.value : 'custom');
    setForm({
      name: sched.name || '',
      direction: sched.direction || 'offline_to_online',
      program_ids: Array.isArray(sched.program_ids) && sched.program_ids.length > 0
        ? sched.program_ids
        : DEFAULT_PROGRAMS.map((p) => p.id),
      org_unit_id: sched.org_unit_id || 'ALL',
      org_unit_name: sched.org_unit_name || 'All Accessible Units',
      cron_expr: sched.cron_expr || '0 2 * * *',
      date_window_mode: sched.date_window_mode || 'lookback',
      lookback_days: Number.isFinite(Number(sched.lookback_days)) ? Number(sched.lookback_days) : 7,
      dry_run: Boolean(sched.dry_run),
      enabled: Boolean(sched.enabled),
    });
  };

  const toggleProgram = (pid) => {
    setForm((prev) => {
      const exists = prev.program_ids.includes(pid);
      return {
        ...prev,
        program_ids: exists
          ? prev.program_ids.filter((id) => id !== pid)
          : [...prev.program_ids, pid],
      };
    });
  };

  const handleSaveSchedule = async () => {
    if (!form.name.trim()) {
      showToast('Please enter a schedule name.', 'error');
      return;
    }
    if (!form.program_ids || form.program_ids.length === 0) {
      showToast('Please select at least one tracker program to schedule.', 'error');
      return;
    }
    if (!form.org_unit_id.trim()) {
      showToast('Please select a target facility or switch scope to All Accessible Units.', 'error');
      return;
    }
    if (!form.cron_expr.trim()) {
      showToast('Please enter a valid 5-field cron expression.', 'error');
      return;
    }

    setSaving(true);
    try {
      const url = editingId
        ? `/api/data-management/dhis2-sync/schedules/${editingId}`
        : '/api/data-management/dhis2-sync/schedules';
      const method = editingId ? 'PUT' : 'POST';
      const res = await fetch(url, {
        method,
        headers: { 'Content-Type': 'application/json', ...authHeader() },
        body: JSON.stringify(form),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(extractErrorMessage(data, `Failed to save schedule (${res.status})`));
      showToast(editingId ? 'DHIS2 sync schedule updated.' : 'DHIS2 sync schedule created.', 'success');
      resetForm();
      fetchSchedules({ silent: true });
    } catch (err) {
      showToast(err.message, 'error');
    } finally {
      setSaving(false);
    }
  };

  const handleToggleSchedule = async (sched) => {
    try {
      const res = await fetch(`/api/data-management/dhis2-sync/schedules/${sched.id}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json', ...authHeader() },
        body: JSON.stringify({ enabled: !sched.enabled }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(extractErrorMessage(data, 'Failed to update schedule'));
      showToast(sched.enabled ? 'Schedule paused.' : 'Schedule enabled.', 'success');
      fetchSchedules({ silent: true });
    } catch (err) {
      showToast(err.message, 'error');
    }
  };

  const handleRunNow = async (sched) => {
    try {
      const res = await fetch(`/api/data-management/dhis2-sync/schedules/${sched.id}/run`, {
        method: 'POST',
        headers: authHeader(),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(extractErrorMessage(data, 'Failed to dispatch scheduled DHIS2 sync'));
      showToast(`Started scheduled DHIS2 sync "${sched.name}" (${data.job_id})`, 'success');
      if (data.job_id) {
        subscribeToJob(data.job_id);
      }
      fetchSchedules({ silent: true });
    } catch (err) {
      showToast(err.message, 'error');
    }
  };

  const handleDeleteSchedule = async (schedId) => {
    try {
      const res = await fetch(`/api/data-management/dhis2-sync/schedules/${schedId}`, {
        method: 'DELETE',
        headers: authHeader(),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(extractErrorMessage(data, 'Failed to delete schedule'));
      showToast('DHIS2 sync schedule deleted.', 'success');
      if (editingId === schedId) resetForm();
      setPendingDeleteSched(null);
      fetchSchedules({ silent: true });
    } catch (err) {
      showToast(err.message, 'error');
    }
  };

  const activeCount = schedules.filter((s) => s.enabled).length;
  const pausedCount = schedules.length - activeCount;

  const programNameMap = useMemo(() => {
    const m = {};
    [...DEFAULT_PROGRAMS, ...programs].forEach((p) => {
      if (p?.id) m[p.id] = p.displayName || p.name || p.id;
    });
    return m;
  }, [programs]);

  const directionSummary = form.direction === 'online_to_offline'
    ? `${vaultConns?.online?.effective_url || 'https://central.dhis2.org'} → ${vaultConns?.offline?.effective_url || 'http://localhost:8080'}`
    : `${vaultConns?.offline?.effective_url || 'http://localhost:8080'} → ${vaultConns?.online?.effective_url || 'https://central.dhis2.org'}`;

  return (
    <div className="space-y-6 w-full">
      <PageHeader
        title="DHIS2 Sync Scheduler"
        breadcrumbs={[
          { label: 'Data Management', to: '/data-management' },
          { label: 'DHIS2 Sync Scheduler' },
        ]}
        actions={
          <div className="flex items-center gap-2">
            <Link
              to="/data-management/dhis2-sync"
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700 transition-colors"
            >
              <ArrowRightLeft className="w-3.5 h-3.5 text-teal-600 dark:text-teal-400" />
              DHIS2 Direct Sync
            </Link>
            <Button
              variant="secondary"
              size="sm"
              icon={<RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />}
              onClick={() => fetchSchedules()}
            >
              Refresh
            </Button>
          </div>
        }
      />

      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <MetricCard
          title="Configured DHIS2 Schedules"
          value={schedules.length}
          subtitle="Automated Offline ↔ Online DHIS2 jobs"
          icon={<Calendar className="w-5 h-5" />}
        />
        <MetricCard
          title="Active Schedules"
          value={activeCount}
          subtitle="Running automatically on cron"
          badge={{
            text: activeCount > 0 ? 'Enabled' : 'Idle',
            variant: activeCount > 0 ? 'success' : 'neutral',
          }}
          icon={<CheckCircle2 className="w-5 h-5" />}
        />
        <MetricCard
          title="Paused Schedules"
          value={pausedCount}
          subtitle="Temporarily suspended jobs"
          badge={{
            text: pausedCount > 0 ? 'Paused' : 'None',
            variant: pausedCount > 0 ? 'warning' : 'neutral',
          }}
          icon={<PauseCircle className="w-5 h-5" />}
        />
      </div>

      {(activeJobId || jobState) && (
        <JobPanel
          jobId={activeJobId}
          jobState={jobState}
          logs={liveLogs}
          isStreaming={isStreaming}
          onCancel={isViewer ? undefined : cancelActiveJob}
          onReset={resetJob}
          title="Scheduled DHIS2 Sync Execution"
        />
      )}

      {!isViewer && (
        <Card>
          <CardHeader className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
            <div>
              <CardTitle className="flex items-center gap-2">
                <Clock className="w-4 h-4 text-teal-600 dark:text-teal-400" />
                {editingId ? 'Edit DHIS2 Sync Schedule' : 'Create Automated DHIS2 Sync Schedule'}
              </CardTitle>
              <CardDescription>
                Schedule recurring direct Tracker synchronizations between Offline and Online DHIS2 instances ({directionSummary}).
              </CardDescription>
            </div>
            {editingId && (
              <Button variant="secondary" size="sm" icon={<X className="w-3.5 h-3.5" />} onClick={resetForm}>
                Cancel Edit
              </Button>
            )}
          </CardHeader>

          <CardContent className="space-y-5">
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
              <TextInput
                label="Schedule Name"
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
                placeholder="Nightly Offline → Online DHIS2 Sync"
              />
              <Select
                label="Synchronization Direction"
                value={form.direction}
                onChange={(e) => {
                  const nextDir = e.target.value;
                  setForm((prev) => ({
                    ...prev,
                    direction: nextDir,
                    org_unit_id: 'ALL',
                    org_unit_name: 'All Accessible Units',
                  }));
                }}
                options={[
                  { value: 'offline_to_online', label: 'Push: Offline → Online DHIS2' },
                  { value: 'online_to_offline', label: 'Pull: Online → Offline DHIS2' },
                ]}
              />
              <Select
                label="Schedule Frequency"
                value={cronPreset}
                onChange={(e) => handlePresetChange(e.target.value)}
                options={CRON_PRESETS.map((p) => ({ value: p.value, label: p.label }))}
              />
              <div>
                <TextInput
                  label="Cron Expression (5-field)"
                  value={form.cron_expr}
                  onChange={(e) => {
                    const v = e.target.value;
                    const match = CRON_PRESETS.find((p) => p.value !== 'custom' && p.value === v.trim());
                    setCronPreset(match ? match.value : 'custom');
                    setForm({ ...form, cron_expr: v });
                  }}
                  placeholder="0 2 * * *"
                />
                <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-1">
                  {describeCron(form.cron_expr)} (local server TZ)
                </p>
              </div>

              <Select
                label="Date Window Mode"
                value={form.date_window_mode}
                onChange={(e) => setForm({ ...form, date_window_mode: e.target.value })}
                options={[
                  { value: 'lookback', label: 'Rolling Lookback Days' },
                  { value: 'all', label: 'All Time (No Date Filter)' },
                ]}
              />

              <TextInput
                label="Lookback Days"
                type="number"
                min={0}
                max={3650}
                disabled={form.date_window_mode === 'all'}
                value={String(form.lookback_days)}
                onChange={(e) => setForm({ ...form, lookback_days: Math.max(0, Number(e.target.value) || 0) })}
              />

              <Select
                label="Organisation Unit Scope"
                value={orgScope}
                onChange={(e) => {
                  const nextScope = e.target.value;
                  if (nextScope === 'ALL') {
                    setForm((prev) => ({
                      ...prev,
                      org_unit_id: 'ALL',
                      org_unit_name: 'All Accessible Units',
                    }));
                  } else {
                    const firstOu = orgUnits[0];
                    setForm((prev) => ({
                      ...prev,
                      org_unit_id: firstOu?.id || '',
                      org_unit_name: firstOu ? (firstOu.display || firstOu.displayName || firstOu.name || firstOu.id) : '',
                    }));
                  }
                }}
                options={[
                  { value: 'ALL', label: 'All Accessible Units' },
                  { value: 'SPECIFIC', label: 'Specific Facility' },
                ]}
              />

              {orgScope === 'SPECIFIC' && (
                <TextInput
                  id="dhis2_sched_facility_search"
                  label="Filter Facilities"
                  placeholder="Type to filter..."
                  leadingIcon={<Search className="w-3.5 h-3.5 text-slate-400" />}
                  trailingIcon={
                    orgSearchQuery ? (
                      <button
                        type="button"
                        onClick={() => setOrgSearchQuery('')}
                        className="text-slate-400 hover:text-slate-600 p-0.5"
                      >
                        <X className="w-3.5 h-3.5" />
                      </button>
                    ) : null
                  }
                  value={orgSearchQuery}
                  onChange={(e) => setOrgSearchQuery(e.target.value)}
                  disabled={loadingMetadata}
                />
              )}

              {orgScope === 'SPECIFIC' && (
                <div className="md:col-span-2 lg:col-span-4">
                  <Select
                    label={`Target Facility (${filteredOrgUnits.length} matches)`}
                    value={form.org_unit_id === 'ALL' ? '' : form.org_unit_id}
                    onChange={(e) => {
                      const uid = e.target.value;
                      const ou = orgUnits.find((item) => item.id === uid);
                      setForm((prev) => ({
                        ...prev,
                        org_unit_id: uid,
                        org_unit_name: ou ? (ou.display || ou.displayName || ou.name || uid) : uid,
                      }));
                    }}
                    options={
                      filteredOrgUnits.length > 0
                        ? filteredOrgUnits.map((o) => ({
                            value: o.id,
                            label: `${o.display || o.displayName || o.name} (${o.id})`,
                          }))
                        : [{ value: '', label: loadingMetadata ? 'Loading...' : 'No facilities found on source DHIS2' }]
                    }
                  />
                </div>
              )}
            </div>

            <div className="space-y-1.5 pt-2 border-t border-slate-100 dark:border-slate-800">
              <div className="flex items-center justify-between">
                <span className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
                  Programs to Sync ({form.program_ids.length} of {programs.length})
                </span>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setForm((prev) => ({ ...prev, program_ids: programs.map((p) => p.id) }))}
                    className="text-xs text-teal-600 dark:text-teal-400 hover:underline font-medium"
                  >
                    All
                  </button>
                  <span className="text-slate-300 dark:text-slate-700">|</span>
                  <button
                    type="button"
                    onClick={() => setForm((prev) => ({ ...prev, program_ids: [] }))}
                    className="text-xs text-slate-400 hover:underline"
                  >
                    Clear
                  </button>
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-2">
                {programs.map((p) => {
                  const isChecked = form.program_ids.includes(p.id);
                  return (
                    <button
                      key={p.id}
                      type="button"
                      onClick={() => toggleProgram(p.id)}
                      className={`flex items-center gap-2 p-2 rounded-md border cursor-pointer transition text-left ${
                        isChecked
                          ? 'border-teal-500 bg-teal-50/40 dark:bg-teal-950/20 text-slate-900 dark:text-slate-100'
                          : 'border-slate-200 dark:border-slate-800 text-slate-600 dark:text-slate-400 hover:bg-slate-50 dark:hover:bg-slate-800/40'
                      }`}
                    >
                      <div className="flex-shrink-0">
                        {isChecked ? (
                          <CheckSquare className="w-3.5 h-3.5 text-teal-600 dark:text-teal-400" />
                        ) : (
                          <Square className="w-3.5 h-3.5 text-slate-400" />
                        )}
                      </div>
                      <div className="min-w-0 flex-1 truncate">
                        <span className="text-xs font-semibold truncate block">{p.displayName || p.name}</span>
                        <span className="text-[10px] font-mono text-slate-400 block">{p.id}</span>
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-4 pt-3 border-t border-slate-100 dark:border-slate-800">
              <div className="flex flex-wrap items-center gap-5">
                <Checkbox
                  label="Dry-Run Only"
                  checked={Boolean(form.dry_run)}
                  onChange={(e) => setForm({ ...form, dry_run: e.target.checked })}
                />
                <Checkbox
                  label="Enable Schedule Immediately"
                  checked={Boolean(form.enabled)}
                  onChange={(e) => setForm({ ...form, enabled: e.target.checked })}
                />
              </div>

              <Button
                variant="primary"
                size="sm"
                loading={saving}
                icon={editingId ? <CheckCircle2 className="w-3.5 h-3.5" /> : <Plus className="w-3.5 h-3.5" />}
                onClick={handleSaveSchedule}
              >
                {editingId ? 'Save DHIS2 Schedule' : 'Add DHIS2 Schedule'}
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Calendar className="w-4 h-4 text-teal-600 dark:text-teal-400" />
            Configured DHIS2 Sync Schedules ({schedules.length})
          </CardTitle>
          <CardDescription>
            Automated Offline ↔ Online DHIS2 cron schedules run while IMNID Hub is running, or can be executed manually with Run Now.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <div className="border border-slate-200 dark:border-slate-800 rounded-lg overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 dark:bg-slate-800 border-b border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-400 uppercase text-[10px]">
                <tr>
                  <th className="p-3">Schedule</th>
                  <th className="p-3">Direction</th>
                  <th className="p-3">Programs &amp; Scope</th>
                  <th className="p-3">Cron &amp; Window</th>
                  <th className="p-3">Last Run</th>
                  <th className="p-3">Status</th>
                  <th className="p-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {loading && schedules.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="p-6 text-center text-slate-500">
                      Loading DHIS2 sync schedules...
                    </td>
                  </tr>
                ) : schedules.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="p-6 text-center text-slate-500">
                      No DHIS2 sync schedules configured yet. Create one above to automate Offline ↔ Online syncing.
                    </td>
                  </tr>
                ) : (
                  schedules.map((s) => (
                    <tr key={s.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                      <td className="p-3">
                        <div className="font-semibold text-slate-800 dark:text-slate-200">{s.name}</div>
                        {s.dry_run && (
                          <div className="text-[11px] text-amber-600 dark:text-amber-400">Dry-Run Only</div>
                        )}
                      </td>
                      <td className="p-3 text-[11px] font-medium text-slate-700 dark:text-slate-300">
                        {s.direction === 'online_to_offline' ? 'Pull: Online → Offline' : 'Push: Offline → Online'}
                      </td>
                      <td className="p-3 text-slate-600 dark:text-slate-400">
                        <div className="font-medium text-slate-800 dark:text-slate-200">{s.org_unit_name || s.org_unit_id}</div>
                        <div className="text-[11px] text-slate-500">
                          {(s.program_ids || []).map((id) => programNameMap[id] || id).join(', ')}
                        </div>
                      </td>
                      <td className="p-3">
                        <div className="font-mono text-teal-700 dark:text-teal-400">{s.cron_expr}</div>
                        <div className="text-[10px] text-slate-400">
                          {describeCron(s.cron_expr)} · {s.date_window_mode === 'all' ? 'All Time' : `${s.lookback_days}d lookback`}
                        </div>
                      </td>
                      <td className="p-3 text-slate-500 dark:text-slate-400 font-mono text-[11px]">
                        <div>{s.last_run_at ? String(s.last_run_at).slice(0, 19).replace('T', ' ') : 'Never'}</div>
                        {s.last_status && (
                          <div className="text-[10px] uppercase text-slate-400">{s.last_status}</div>
                        )}
                      </td>
                      <td className="p-3">
                        <Badge variant={s.enabled ? 'success' : 'neutral'}>
                          {s.enabled ? 'Active' : 'Paused'}
                        </Badge>
                      </td>
                      <td className="p-3 text-right whitespace-nowrap space-x-1.5">
                        {!isViewer && (
                          <>
                            <Button
                              variant="secondary"
                              size="sm"
                              icon={<Edit3 className="w-3 h-3" />}
                              onClick={() => handleStartEdit(s)}
                            >
                              Edit
                            </Button>
                            <Button variant="secondary" size="sm" onClick={() => handleToggleSchedule(s)}>
                              {s.enabled ? 'Pause' : 'Enable'}
                            </Button>
                            <Button
                              variant="primary"
                              size="sm"
                              icon={<Play className="w-3 h-3" />}
                              onClick={() => handleRunNow(s)}
                            >
                              Run Now
                            </Button>
                            <Button
                              variant="secondary"
                              size="sm"
                              aria-label={`Delete schedule ${s.name}`}
                              icon={<Trash2 className="w-3 h-3" />}
                              onClick={() => setPendingDeleteSched(s)}
                            />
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

      <ConfirmDialog
        isOpen={Boolean(pendingDeleteSched)}
        onClose={() => setPendingDeleteSched(null)}
        title="Delete DHIS2 Sync Schedule?"
        message={`Permanently delete scheduled DHIS2 sync "${pendingDeleteSched?.name || ''}" (${pendingDeleteSched?.cron_expr || ''})?`}
        confirmText="Delete Schedule"
        onConfirm={() => pendingDeleteSched && handleDeleteSchedule(pendingDeleteSched.id)}
      />
    </div>
  );
};

export default Dhis2SyncSchedulerPage;
