import React, { useState, useEffect, useCallback, useRef } from 'react';
import { useSearchParams, Link } from 'react-router-dom';
import {
  Clock,
  Play,
  Trash2,
  Plus,
  RefreshCw,
  Calendar,
  CheckCircle2,
  PauseCircle,
  Activity,
  Edit3,
  X,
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
  StatusBadge,
  JobPanel,
  ConfirmDialog,
  MetricCard,
  Select,
  TextInput,
  OptionCard,
  ScheduleBuilder,
  describeCronExpression,
  formatScheduleTimestamp,
} from '../../ui';
import { useAuth } from '../../context/AuthContext';
import { useToast } from '../../ui/ToastProvider';
import { useInteropJob } from './useInteropJob';
import { useVisitTypes } from './useVisitTypes';
import NeonatalTargetSelector, {
  canUseNeonatalNidTarget,
  classifyVisitTypesProgram,
  normalizeVisitTypeList,
} from './NeonatalTargetSelector';
import SearchableFacilitySelect from './SearchableFacilitySelect';
import TrackerEngineOptionsPanel from './TrackerEngineOptionsPanel';
import MultiVisitTypeSelect from './MultiVisitTypeSelect';

const SCHEDULER_MODULES = [
  'interop_bahmni_scheduled',
  'interop_o3_scheduled',
  'interop_bahmni',
  'interop_o3',
];

const defaultScheduleForm = (system = 'bahmni', facilityName = 'Adama Teaching Hospital') => ({
  name: system === 'o3' ? 'Nightly OpenMRS 3 Sync' : 'Nightly Bahmni Sync',
  system,
  extraction_mode: 'auto',
  mapping_mode: 'system',
  facility_name: facilityName,
  visit_type_name: 'Delivery',
  visit_type_names: ['Delivery'],
  dhis2_target: 'online',
  cron_expr: '0 2 * * *',
  lookback_days: 1,
  dry_run: false,
  use_tracker_api: true,
  batch_size: 50,
  atomic_mode: 'OBJECT',
  incremental: true,
  emit_fhir_bundle: true,
  push_fhir_shr: false,
  neonatal_target: 'ncf',
  enabled: true,
});

/**
 * Interoperability Sync Scheduler Page
 * Dedicated management interface for automated cron-based EMR -> DHIS2 Tracker syncs.
 */
const SchedulerPage = () => {
  const { authHeader, isViewer } = useAuth();
  const { showToast } = useToast();
  const [searchParams] = useSearchParams();
  const initialSystem = searchParams.get('system') === 'o3' ? 'o3' : 'bahmni';

  const [schedules, setSchedules] = useState([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [editingId, setEditingId] = useState(null);
  const [pendingDeleteSched, setPendingDeleteSched] = useState(null);
  const [showEngineOptions, setShowEngineOptions] = useState(false);
  const [form, setForm] = useState(() => defaultScheduleForm(initialSystem));

  const refreshRef = useRef(null);

  const {
    facilities,
    activeJobId,
    jobState,
    liveLogs,
    isStreaming,
    subscribeToJob,
    cancelActiveJob,
    resetJob,
  } = useInteropJob({
    autoAttachModules: SCHEDULER_MODULES,
    onJobComplete: () => {
      refreshRef.current?.();
    },
  });

  const {
    visitTypes,
    loadingVisitTypes,
    handleLoadVisitTypes,
  } = useVisitTypes(form.system);

  // Sync query param ?system=bahmni|o3 when navigating from Bahmni/O3 pipeline pages
  useEffect(() => {
    const paramSys = searchParams.get('system');
    if ((paramSys === 'bahmni' || paramSys === 'o3') && !editingId) {
      setForm((prev) => ({
        ...prev,
        system: paramSys,
        name:
          prev.name === 'Nightly Bahmni Sync' || prev.name === 'Nightly OpenMRS 3 Sync'
            ? paramSys === 'o3'
              ? 'Nightly OpenMRS 3 Sync'
              : 'Nightly Bahmni Sync'
            : prev.name,
      }));
    }
  }, [searchParams, editingId]);

  // Default facility to first registered facility if default name isn't present
  useEffect(() => {
    if (!facilities || facilities.length === 0 || editingId) return;
    setForm((prev) =>
      facilities.some((f) => f.name === prev.facility_name)
        ? prev
        : { ...prev, facility_name: facilities[0].name }
    );
  }, [facilities, editingId]);

  const fetchSchedules = useCallback(async ({ silent = false } = {}) => {
    if (!silent) setLoading(true);
    try {
      const res = await fetch('/api/v1/interop/schedules', { headers: authHeader() });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || `Failed to load schedules (${res.status})`);
      }
      const data = await res.json();
      setSchedules(data.schedules || []);
    } catch (err) {
      console.error('Failed to load schedules:', err);
      if (!silent) showToast(err.message || 'Could not load schedules', 'error');
    } finally {
      if (!silent) setLoading(false);
    }
  }, [authHeader, showToast]);

  refreshRef.current = () => fetchSchedules({ silent: true });

  useEffect(() => {
    fetchSchedules();
    const timer = setInterval(() => {
      fetchSchedules({ silent: true });
    }, 15000);
    return () => clearInterval(timer);
  }, [fetchSchedules]);

  const resetForm = () => {
    setEditingId(null);
    const defaultFac = facilities?.[0]?.name || 'Adama Teaching Hospital';
    setForm(defaultScheduleForm(initialSystem, defaultFac));
  };

  const handleStartEdit = (sched) => {
    const parsedVts = normalizeVisitTypeList(sched.visit_type_name, sched.visit_type_names);
    const effectiveVts = parsedVts.length > 0 ? parsedVts : ['Delivery'];
    setEditingId(sched.id);
    setForm({
      name: sched.name || '',
      system: sched.system || 'bahmni',
      extraction_mode: sched.extraction_mode || 'auto',
      mapping_mode: sched.mapping_mode || 'system',
      facility_name: sched.facility_name || '',
      visit_type_name: effectiveVts.join(', '),
      visit_type_names: effectiveVts,
      dhis2_target: sched.dhis2_target || 'online',
      cron_expr: sched.cron_expr || '0 2 * * *',
      lookback_days: Number.isFinite(Number(sched.lookback_days)) ? Number(sched.lookback_days) : 1,
      dry_run: Boolean(sched.dry_run),
      use_tracker_api: sched.use_tracker_api !== false,
      batch_size: Number(sched.batch_size) || 50,
      atomic_mode: sched.atomic_mode === 'ALL' ? 'ALL' : 'OBJECT',
      incremental: Boolean(sched.incremental),
      emit_fhir_bundle: Boolean(sched.emit_fhir_bundle),
      push_fhir_shr: Boolean(sched.push_fhir_shr),
      neonatal_target: sched.neonatal_target || 'ncf',
      enabled: Boolean(sched.enabled),
    });
  };

  const handleSaveSchedule = async () => {
    if (!form.name.trim()) {
      showToast('Please enter a schedule name.', 'error');
      return;
    }
    if (!form.facility_name.trim()) {
      showToast('Please select a target facility.', 'error');
      return;
    }
    const selectedVts = normalizeVisitTypeList(form.visit_type_name, form.visit_type_names);
    if (selectedVts.length === 0) {
      showToast('Please select at least one visit type.', 'error');
      return;
    }
    if (classifyVisitTypesProgram(form.visit_type_name, selectedVts) === 'mixed') {
      showToast('Cannot mix Maternal and Neonatal visit types in one schedule.', 'error');
      return;
    }
    if (!form.cron_expr.trim()) {
      showToast('Please enter a valid 5-field cron expression.', 'error');
      return;
    }

    setSaving(true);
    try {
      const effectiveVts = form.system === 'o3' ? [selectedVts[0]] : selectedVts;
      const effectiveVtLabel = effectiveVts.join(', ');
      const eligibleNid = canUseNeonatalNidTarget({
        facilities,
        facilityName: form.facility_name,
        visitTypeName: effectiveVtLabel,
        visitTypeNames: effectiveVts,
      });
      const payload = {
        ...form,
        visit_type_name: effectiveVtLabel,
        visit_type_names: effectiveVts,
        neonatal_target: eligibleNid && form.neonatal_target === 'nid' ? 'nid' : 'ncf',
      };
      const url = editingId
        ? `/api/v1/interop/schedules/${editingId}`
        : '/api/v1/interop/schedules';
      const method = editingId ? 'PUT' : 'POST';
      const res = await fetch(url, {
        method,
        headers: { 'Content-Type': 'application/json', ...authHeader() },
        body: JSON.stringify(payload),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `Failed to save schedule (${res.status})`);
      showToast(editingId ? 'Schedule updated.' : 'Cron schedule created.', 'success');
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
      fetchSchedules({ silent: true });
    } catch (err) {
      showToast(err.message, 'error');
    }
  };

  const handleRunScheduleNow = async (sched) => {
    try {
      const res = await fetch(`/api/v1/interop/schedules/${sched.id}/run`, {
        method: 'POST',
        headers: authHeader(),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || 'Failed to run schedule');
      showToast(`Dispatched scheduled sync "${sched.name}" (${data.job_id})`, 'success');
      if (data.job_id) {
        subscribeToJob(data.job_id, {
          action: `Scheduled Sync: ${sched.name}`,
          status: 'running',
          progress: 0,
        });
      }
      fetchSchedules({ silent: true });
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
      if (editingId === schedId) resetForm();
      setPendingDeleteSched(null);
      fetchSchedules({ silent: true });
    } catch (err) {
      showToast(err.message, 'error');
    }
  };

  const activeCount = schedules.filter((s) => s.enabled).length;
  const pausedCount = schedules.length - activeCount;

  const visitTypeOptions = Array.from(
    new Set([
      ...(form.visit_type_names || []),
      'Delivery',
      'Labour',
      'Gyn',
      'IPD',
      'NICU',
      ...(visitTypes || []).map((v) => v.name).filter(Boolean),
    ].filter(Boolean))
  ).map((name) => ({ value: name, label: name }));

  return (
    <div className="space-y-6 w-full">
      <PageHeader
        hero
        accent="violet"
        icon={<Clock className="w-5 h-5" />}
        title="Automated Sync Scheduler"
        subtitle="Schedule recurring Bahmni 2.x and OpenMRS 3.x Tracker synchronizations with visual time pickers."
        breadcrumbs={[
          { label: 'Interoperability', to: '/interop' },
          { label: 'Sync Scheduler' },
        ]}
        actions={
          <div className="flex items-center gap-2">
            <Link
              to="/interop/mediator"
              className="inline-flex items-center gap-1.5 px-3 py-2 text-xs font-semibold rounded-xl border border-slate-200/90 dark:border-slate-700 bg-white dark:bg-slate-800/90 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800 shadow-xs transition-all"
            >
              <Activity className="w-3.5 h-3.5 text-violet-600 dark:text-violet-400" />
              Mediator &amp; Checkpoints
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

      {/* Metrics Row */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <MetricCard
          title="Configured Schedules"
          value={schedules.length}
          subtitle="Bahmni 2.x & OpenMRS 3.x cron jobs"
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

      {/* Live Job Stream when "Run Now" is triggered */}
      {(activeJobId || jobState) && (
        <JobPanel
          jobId={activeJobId}
          jobState={jobState}
          logs={liveLogs}
          isStreaming={isStreaming}
          onCancel={isViewer ? undefined : cancelActiveJob}
          onReset={resetJob}
          autoSaveOnComplete={false}
          title={jobState?.action || 'Scheduled Sync Execution'}
        />
      )}

      {/* Create / Edit Schedule Card */}
      {!isViewer && (
        <Card>
          <CardHeader className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
            <div>
              <CardTitle className="flex items-center gap-2">
                <Clock className="w-4 h-4 text-teal-600 dark:text-teal-400" />
                {editingId ? 'Edit Scheduled Sync' : 'Create Automated Sync Schedule'}
              </CardTitle>
              <CardDescription>
                Schedule recurring incremental or full synchronizations from Bahmni (OpenMRS 2.x) or OpenMRS 3.x into DHIS2 Tracker.
              </CardDescription>
            </div>
            {editingId && (
              <Button variant="secondary" size="sm" icon={<X className="w-3.5 h-3.5" />} onClick={resetForm}>
                Cancel Edit
              </Button>
            )}
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
              <TextInput
                label="Schedule Name"
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
                placeholder="Nightly Facility Sync"
              />
              <Select
                label="EMR System"
                value={form.system}
                onChange={(e) => setForm({ ...form, system: e.target.value })}
                options={[
                  { value: 'bahmni', label: 'Bahmni (OpenMRS 2.x)' },
                  { value: 'o3', label: 'OpenMRS 3.x (FHIR R4 / REST)' },
                ]}
              />
              <SearchableFacilitySelect
                id="scheduler-facility-select"
                label="Target Facility"
                value={form.facility_name}
                facilities={facilities}
                onSelect={(fac) => {
                  const keepNid = canUseNeonatalNidTarget({
                    facilities,
                    facilityCode: fac.code || '',
                    facilityName: fac.name,
                    visitTypeName: form.visit_type_name,
                  });
                  setForm({
                    ...form,
                    facility_name: fac.name,
                    neonatal_target: keepNid ? form.neonatal_target : 'ncf',
                  });
                }}
              />
              <div>
                <div className="flex items-center justify-between mb-1">
                  <label htmlFor="scheduler-visit-type" className="text-xs font-semibold text-slate-700 dark:text-slate-300">
                    Visit Type
                  </label>
                  <button
                    type="button"
                    onClick={() => handleLoadVisitTypes(form.system, null)}
                    disabled={loadingVisitTypes}
                    className="text-[11px] font-bold text-teal-600 dark:text-teal-400 hover:underline flex items-center gap-1"
                  >
                    <RefreshCw className={`w-3 h-3 ${loadingVisitTypes ? 'animate-spin' : ''}`} />
                    Load from EMR
                  </button>
                </div>
                {form.system === 'bahmni' ? (
                  <MultiVisitTypeSelect
                    id="scheduler-visit-type"
                    ariaLabel="Visit Type"
                    value={form.visit_type_names}
                    onChange={(nextList) => {
                      const nextLabel = nextList.join(', ');
                      const keepNid = canUseNeonatalNidTarget({
                        facilities,
                        facilityName: form.facility_name,
                        visitTypeName: nextLabel,
                        visitTypeNames: nextList,
                      });
                      setForm({
                        ...form,
                        visit_type_names: nextList,
                        visit_type_name: nextLabel,
                        neonatal_target: keepNid ? form.neonatal_target : 'ncf',
                      });
                    }}
                    options={visitTypeOptions}
                  />
                ) : (
                  <Select
                    id="scheduler-visit-type"
                    aria-label="Visit Type"
                    value={(form.visit_type_names || [])[0] || form.visit_type_name}
                    onChange={(e) => {
                      const nextVt = e.target.value;
                      const keepNid = canUseNeonatalNidTarget({
                        facilities,
                        facilityName: form.facility_name,
                        visitTypeName: nextVt,
                      });
                      setForm({
                        ...form,
                        visit_type_name: nextVt,
                        visit_type_names: nextVt ? [nextVt] : [],
                        neonatal_target: keepNid ? form.neonatal_target : 'ncf',
                      });
                    }}
                    options={visitTypeOptions}
                  />
                )}
              </div>

              <div className="md:col-span-2 lg:col-span-3">
                <ScheduleBuilder
                  value={form.cron_expr}
                  onChange={(nextCron) => setForm({ ...form, cron_expr: nextCron })}
                  timezoneLabel="Local server time (Africa/Addis_Ababa)"
                  idPrefix="interop-sched"
                />
              </div>
              <TextInput
                label="Lookback Days"
                type="number"
                min={0}
                max={365}
                value={String(form.lookback_days)}
                onChange={(e) => setForm({ ...form, lookback_days: Math.max(0, Number(e.target.value) || 0) })}
              />
              <Select
                label="DHIS2 Target"
                value={form.dhis2_target}
                onChange={(e) => setForm({ ...form, dhis2_target: e.target.value })}
                options={[
                  { value: 'online', label: 'Online DHIS2 (Central)' },
                  { value: 'offline', label: 'Offline DHIS2 (Local)' },
                ]}
              />

              {form.system === 'o3' ? (
                <Select
                  label="O3 Extraction Mode"
                  value={form.extraction_mode}
                  onChange={(e) => setForm({ ...form, extraction_mode: e.target.value })}
                  options={[
                    { value: 'auto', label: 'Auto (FHIR R4 + REST)' },
                    { value: 'fhir', label: 'FHIR R4 Only' },
                    { value: 'rest', label: 'REST v1 Only' },
                  ]}
                />
              ) : (
                <Select
                  label="Bahmni Mapping Mode"
                  value={form.mapping_mode}
                  onChange={(e) => setForm({ ...form, mapping_mode: e.target.value })}
                  options={[
                    { value: 'system', label: 'System Mapping (Built-in)' },
                    { value: 'upload', label: 'Default / Custom Mapping' },
                  ]}
                />
              )}

              <div className="md:col-span-2 lg:col-span-3">
                <NeonatalTargetSelector
                  value={form.neonatal_target}
                  onChange={(val) => setForm({ ...form, neonatal_target: val })}
                  facilities={facilities}
                  facilityName={form.facility_name}
                  visitTypeName={form.visit_type_name}
                  visitTypeNames={form.visit_type_names}
                  namePrefix="scheduler"
                />
              </div>

              <div className="md:col-span-2 lg:col-span-3 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 pt-2">
                <OptionCard
                  id="sched-opt-incremental"
                  title="Incremental Delta"
                  description="Resume from last synced watermark"
                  checked={Boolean(form.incremental)}
                  onChange={(e) => setForm({ ...form, incremental: e.target.checked })}
                />
                <OptionCard
                  id="sched-opt-emit-fhir"
                  title="Emit FHIR R4 Bundle"
                  description="Generate HL7 FHIR bundle artifact"
                  checked={Boolean(form.emit_fhir_bundle)}
                  onChange={(e) =>
                    setForm({
                      ...form,
                      emit_fhir_bundle: e.target.checked,
                      push_fhir_shr: e.target.checked ? form.push_fhir_shr : false,
                    })
                  }
                />
                <OptionCard
                  id="sched-opt-push-shr"
                  title="Push to FHIR SHR"
                  description="Forward bundle to External SHR"
                  badge="Auto-enables FHIR"
                  checked={Boolean(form.push_fhir_shr)}
                  onChange={(e) =>
                    setForm({
                      ...form,
                      push_fhir_shr: e.target.checked,
                      emit_fhir_bundle: e.target.checked ? true : form.emit_fhir_bundle,
                    })
                  }
                />
                <OptionCard
                  id="sched-opt-dry-run"
                  title="Dry-Run Only"
                  description="Validate without writing to DHIS2"
                  checked={Boolean(form.dry_run)}
                  onChange={(e) => setForm({ ...form, dry_run: e.target.checked })}
                />
              </div>
              <div className="md:col-span-2 lg:col-span-4">
                <TrackerEngineOptionsPanel
                  form={form}
                  setForm={setForm}
                  isOpen={showEngineOptions}
                  onToggle={() => setShowEngineOptions((v) => !v)}
                  idPrefix="sched"
                />
              </div>
            </div>

            <div className="flex justify-end pt-2 border-t border-slate-100 dark:border-slate-800">
              <Button
                variant="primary"
                size="sm"
                loading={saving}
                icon={editingId ? <CheckCircle2 className="w-3.5 h-3.5" /> : <Plus className="w-3.5 h-3.5" />}
                onClick={handleSaveSchedule}
              >
                {editingId ? 'Save Schedule Changes' : 'Add Schedule'}
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      {/* Schedules Table Card */}
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Calendar className="w-4 h-4 text-teal-600 dark:text-teal-400" />
            Configured Sync Schedules ({schedules.length})
          </CardTitle>
          <CardDescription>
            Background cron jobs execute automatically while IMNID Hub is running, and can also be triggered immediately with Run Now.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <div className="border border-slate-200 dark:border-slate-800 rounded-lg overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 dark:bg-slate-800 border-b border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-400 uppercase text-[10px]">
                <tr>
                  <th className="p-3">Schedule</th>
                  <th className="p-3">EMR</th>
                  <th className="p-3">Facility / Visit Type</th>
                  <th className="p-3">Cron Expression</th>
                  <th className="p-3">Last Run</th>
                  <th className="p-3">Status</th>
                  <th className="p-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {loading && schedules.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="p-6 text-center text-slate-500">
                      Loading schedules...
                    </td>
                  </tr>
                ) : schedules.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="p-6 text-center text-slate-500">
                      No automated sync schedules configured yet. Create one above to enable unattended syncing.
                    </td>
                  </tr>
                ) : (
                  schedules.map((s) => (
                    <tr key={s.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                      <td className="p-3">
                        <div className="font-semibold text-slate-800 dark:text-slate-200">{s.name}</div>
                        <div className="text-[11px] text-slate-500 dark:text-slate-400">
                          {s.dhis2_target === 'offline' ? 'Offline DHIS2' : 'Online DHIS2'}
                          {s.use_tracker_api === false ? ' · Legacy 2.3x' : ''}
                          {s.neonatal_target === 'nid' ? ' · EMR → NID' : ''}
                          {s.incremental ? ' · Incremental' : ' · Full'}
                          {s.dry_run ? ' · Dry-Run' : ''}
                        </div>
                      </td>
                      <td className="p-3 uppercase font-mono text-[11px] text-slate-700 dark:text-slate-300">
                        {s.system === 'o3' ? 'OpenMRS 3' : 'Bahmni 2.x'}
                      </td>
                      <td className="p-3 text-slate-600 dark:text-slate-400">
                        <div className="font-medium text-slate-800 dark:text-slate-200">{s.facility_name}</div>
                        <div className="text-[11px] text-slate-500">{s.visit_type_name} · {s.lookback_days}d lookback</div>
                      </td>
                      <td className="p-3">
                        <div className="font-mono text-teal-700 dark:text-teal-400">{s.cron_expr}</div>
                        <div className="text-[10px] text-slate-400">{describeCronExpression(s.cron_expr)}</div>
                      </td>
                      <td className="p-3 text-slate-500 dark:text-slate-400 font-mono text-[11px]">
                        <div>{formatScheduleTimestamp(s.last_run_at)}</div>
                        {(s.last_status || s.last_job_id) && (
                          <div className="mt-1 flex flex-wrap items-center gap-1.5">
                            {s.last_status && (
                              <StatusBadge status={s.last_status} size="xs" />
                            )}
                            {Number.isFinite(s.last_success_count) && (
                              <span className="text-[10px] font-sans text-slate-600 dark:text-slate-300">
                                {s.last_success_count} synced
                                {Number(s.last_fail_count) > 0 ? ` · ${s.last_fail_count} err` : ''}
                              </span>
                            )}
                            {s.last_job_id && (
                              <Link
                                to="/jobs"
                                className="text-[10px] text-teal-600 dark:text-teal-400 hover:underline"
                                title={s.last_job_message || `Inspect job ${s.last_job_id}`}
                              >
                                #{s.last_job_id}
                              </Link>
                            )}
                          </div>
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
                              onClick={() => handleRunScheduleNow(s)}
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
        title="Delete Cron Schedule?"
        message={`Permanently delete scheduled sync "${pendingDeleteSched?.name || ''}" (${pendingDeleteSched?.cron_expr || ''})?`}
        confirmText="Delete Schedule"
        onConfirm={() => pendingDeleteSched && handleDeleteSchedule(pendingDeleteSched.id)}
      />
    </div>
  );
};

export default SchedulerPage;
