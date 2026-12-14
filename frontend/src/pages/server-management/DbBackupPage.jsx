import React, { useState, useEffect, useCallback, useRef } from 'react';
import { Link } from 'react-router-dom';
import {
  HardDrive,
  Database,
  Server,
  Play,
  RefreshCw,
  Download,
  Trash2,
  Clock,
  Plus,
  Edit3,
  PauseCircle,
  CheckCircle2,
  ShieldCheck,
  FolderOpen,
  X,
  Wifi,
  ChevronDown,
  ChevronRight,
  FileArchive,
  FileCode2,
  FolderUp,
  AlertTriangle,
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
  Checkbox,
  Modal,
  ScheduleBuilder,
  describeCronExpression,
  formatScheduleTimestamp,
} from '../../ui';
import { useAuth } from '../../context/AuthContext';
import { useToast } from '../../ui/ToastProvider';
import { useDataManagementJob } from '../data-management/useDataManagementJob';
import { extractErrorMessage } from '../../utils/errors';

const FILE_FORMAT_OPTIONS = [
  { value: 'sql.gz', label: 'Compressed SQL (.sql.gz — Recommended, ~10x smaller)' },
  { value: 'sql', label: 'Plain SQL (.sql — Uncompressed)' },
];

const TARGET_MODE_OPTIONS = [
  { value: 'local', label: 'Local Server (Same Machine — Auto-detect Docker)' },
  { value: 'ssh', label: 'Remote Linux Server (via SSH)' },
];

const defaultConfig = () => ({
  name: 'Nightly OpenMRS 3 DB Backup',
  target_mode: 'local',
  container_name: '',
  project_dir: '',
  db_name: 'openmrs',
  db_user: '',
  db_password: '',
  ssh_host: '',
  ssh_port: 22,
  ssh_username: '',
  ssh_password: '',
  ssh_use_sudo: false,
  output_dir: '/home/backup',
  filename_prefix: 'openmrs-backup',
  file_format: 'sql.gz',
  retention_count: 30,
  catch_up_missed: true,
  cron_expr: '0 2 * * *',
  enabled: true,
});

const DbBackupPage = () => {
  const { isViewer } = useAuth();
  const { showToast } = useToast();
  const {
    authHeader,
    activeJobId,
    jobState,
    liveLogs,
    isStreaming,
    subscribeToJob,
    cancelActiveJob,
    resetJob,
  } = useDataManagementJob();

  const [form, setForm] = useState(() => defaultConfig());
  const [envStatus, setEnvStatus] = useState(null);
  const [schedules, setSchedules] = useState([]);
  const [backupListing, setBackupListing] = useState({ files: [], count: 0, total_size_human: '0 B', directory: null });
  const [loading, setLoading] = useState(true);
  const [testingConn, setTestingConn] = useState(false);
  const [connTestResult, setConnTestResult] = useState(null);
  const [runningManual, setRunningManual] = useState(false);
  const [savingSchedule, setSavingSchedule] = useState(false);
  const [editingScheduleId, setEditingScheduleId] = useState(null);
  const [showAdvancedDb, setShowAdvancedDb] = useState(false);
  const [useCustomDbCreds, setUseCustomDbCreds] = useState(false);
  const [pendingDeleteSched, setPendingDeleteSched] = useState(null);
  const [pendingDeleteFile, setPendingDeleteFile] = useState(null);
  const [folderModalOpen, setFolderModalOpen] = useState(false);
  const [folderBrowser, setFolderBrowser] = useState({
    loading: false,
    current_path: '/home/backup',
    parent_path: '/home',
    writable: true,
    directories: [],
    shortcuts: [],
    error: '',
  });

  const refreshRef = useRef(null);
  const authHeaderRef = useRef(authHeader);
  authHeaderRef.current = authHeader;
  const outputDirRef = useRef(form.output_dir);
  outputDirRef.current = form.output_dir;

  const fetchAllData = useCallback(
    async ({ silent = false, dirOverride = null } = {}) => {
      if (!silent) setLoading(true);
      const rawDir = String(dirOverride ?? outputDirRef.current ?? '/home/backup').trim() || '/home/backup';
      const targetDir = rawDir.startsWith('[Local') ? '/home/backup' : rawDir;
      const hdrs = authHeaderRef.current ? authHeaderRef.current() : {};
      try {
        const [statusRes, schedRes, filesRes] = await Promise.all([
          fetch(`/api/server-management/openmrs/status?output_dir=${encodeURIComponent(targetDir)}`, {
            headers: hdrs,
          }),
          fetch('/api/server-management/backups/schedules', { headers: hdrs }),
          fetch(`/api/server-management/backups/files?output_dir=${encodeURIComponent(targetDir)}`, {
            headers: hdrs,
          }),
        ]);
        if (statusRes.ok) {
          setEnvStatus(await statusRes.json());
        }
        if (schedRes.ok) {
          const sData = await schedRes.json();
          setSchedules(sData.schedules || []);
        }
        if (filesRes.ok) {
          setBackupListing(await filesRes.json());
        }
      } catch (err) {
        if (!silent) showToast(err.message || 'Could not load backup workspace', 'error');
      } finally {
        if (!silent) setLoading(false);
      }
    },
    [showToast]
  );

  refreshRef.current = () => fetchAllData({ silent: true });

  useEffect(() => {
    fetchAllData();
    const timer = setInterval(() => {
      refreshRef.current?.();
    }, 15000);
    return () => clearInterval(timer);
  }, [fetchAllData]);

  useEffect(() => {
    if (jobState?.status === 'completed' || jobState?.status === 'failed' || jobState?.status === 'canceled') {
      refreshRef.current?.();
    }
  }, [jobState?.status]);

  const updateField = (key, value) => {
    setForm((prev) => ({ ...prev, [key]: value }));
  };

  const loadServerDirectory = async (pathToOpen) => {
    setFolderBrowser((prev) => ({ ...prev, loading: true, error: '' }));
    try {
      const target = String(pathToOpen || '/home/backup').trim();
      const safeTarget = target.startsWith('[Local') ? '/home/backup' : target;
      const res = await fetch(
        `/api/server-management/filesystem/list?path=${encodeURIComponent(safeTarget)}`,
        { headers: authHeader() }
      );
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(extractErrorMessage(data, 'Could not list server directories'));
      }
      setFolderBrowser({
        loading: false,
        current_path: data.current_path || safeTarget,
        parent_path: data.parent_path || null,
        writable: Boolean(data.writable),
        directories: data.directories || [],
        shortcuts: data.shortcuts || [],
        error: data.error || '',
      });
    } catch (err) {
      setFolderBrowser((prev) => ({ ...prev, loading: false, error: err.message }));
    }
  };

  const openServerFolderBrowser = () => {
    setFolderModalOpen(true);
    loadServerDirectory(form.output_dir || '/home/backup');
  };

  const isInvalidOutputDir = (dirVal) => {
    const clean = String(dirVal || '').trim();
    return !clean || clean.startsWith('[Local') || !clean.startsWith('/');
  };

  const handleTestConnection = async () => {
    setTestingConn(true);
    setConnTestResult(null);
    try {
      const res = await fetch('/api/server-management/openmrs/test-connection', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeader() },
        body: JSON.stringify({
          target_mode: form.target_mode,
          container_name: form.container_name,
          project_dir: form.project_dir,
          db_name: form.db_name,
          db_user: useCustomDbCreds ? form.db_user : '',
          db_password: useCustomDbCreds ? form.db_password : '',
          ssh_host: form.ssh_host,
          ssh_port: Number(form.ssh_port || 22),
          ssh_username: form.ssh_username,
          ssh_password: form.ssh_password,
          ssh_use_sudo: Boolean(form.ssh_use_sudo),
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(extractErrorMessage(data, `Connection test failed (${res.status})`));
      }
      setConnTestResult(data);
      if (data.ok) {
        showToast(data.detail || 'OpenMRS 3 database connection verified.', 'success');
      } else {
        showToast(data.detail || 'Database connection check failed.', 'error');
      }
    } catch (err) {
      setConnTestResult({ ok: false, detail: err.message });
      showToast(err.message || 'Connection test failed', 'error');
    } finally {
      setTestingConn(false);
    }
  };

  const handleBackupNow = async () => {
    if (isViewer) return;
    if (isInvalidOutputDir(form.output_dir)) {
      showToast('Please select a real server folder path (such as /home/backup).', 'error');
      return;
    }
    setRunningManual(true);
    try {
      const res = await fetch('/api/server-management/backups/run', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeader() },
        body: JSON.stringify({
          target_mode: form.target_mode,
          container_name: form.container_name,
          project_dir: form.project_dir,
          db_name: form.db_name,
          db_user: useCustomDbCreds ? form.db_user : '',
          db_password: useCustomDbCreds ? form.db_password : '',
          ssh_host: form.ssh_host,
          ssh_port: Number(form.ssh_port || 22),
          ssh_username: form.ssh_username,
          ssh_password: form.ssh_password,
          ssh_use_sudo: Boolean(form.ssh_use_sudo),
          output_dir: form.output_dir,
          filename_prefix: form.filename_prefix,
          file_format: form.file_format,
          retention_count: Math.max(0, Number(form.retention_count || 0)),
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(extractErrorMessage(data, `Backup failed to start (${res.status})`));
      }
      showToast(`Started OpenMRS 3 backup (.${data.file_format}) -> ${data.output_dir}`, 'success');
      subscribeToJob(data.job_id);
    } catch (err) {
      showToast(err.message || 'Failed to start backup', 'error');
    } finally {
      setRunningManual(false);
    }
  };

  const handleSaveSchedule = async (e) => {
    e.preventDefault();
    if (isViewer) return;
    if (!form.name.trim()) {
      showToast('Please enter a schedule name.', 'error');
      return;
    }
    if (isInvalidOutputDir(form.output_dir)) {
      showToast('Please select a real server folder path (such as /home/backup).', 'error');
      return;
    }
    setSavingSchedule(true);
    try {
      const payload = {
        name: form.name.trim(),
        target_mode: form.target_mode,
        container_name: form.container_name.trim(),
        project_dir: form.project_dir.trim(),
        db_name: form.db_name.trim() || 'openmrs',
        db_user: useCustomDbCreds ? form.db_user.trim() : '',
        ...(useCustomDbCreds && form.db_password ? { db_password: form.db_password } : {}),
        ...(editingScheduleId && !useCustomDbCreds ? { clear_db_credentials: true } : {}),
        ssh_host: form.ssh_host.trim(),
        ssh_port: Number(form.ssh_port || 22),
        ssh_username: form.ssh_username.trim(),
        ...(form.ssh_password ? { ssh_password: form.ssh_password } : {}),
        ssh_use_sudo: Boolean(form.ssh_use_sudo),
        output_dir: form.output_dir.trim() || '/home/backup',
        filename_prefix: form.filename_prefix.trim() || 'openmrs-backup',
        file_format: form.file_format,
        retention_count: Math.max(0, Number(form.retention_count || 0)),
        catch_up_missed: Boolean(form.catch_up_missed),
        cron_expr: form.cron_expr,
        enabled: Boolean(form.enabled),
      };

      const url = editingScheduleId
        ? `/api/server-management/backups/schedules/${editingScheduleId}`
        : '/api/server-management/backups/schedules';
      const method = editingScheduleId ? 'PUT' : 'POST';

      const res = await fetch(url, {
        method,
        headers: { 'Content-Type': 'application/json', ...authHeader() },
        body: JSON.stringify(payload),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(extractErrorMessage(data, `Could not save schedule (${res.status})`));
      }
      showToast(
        editingScheduleId
          ? `Updated backup schedule "${data.schedule?.name}"`
          : `Created automatic backup schedule "${data.schedule?.name}"`,
        'success'
      );
      setEditingScheduleId(null);
      setUseCustomDbCreds(false);
      setForm((prev) => ({ ...prev, db_user: '', db_password: '', ssh_password: '' }));
      fetchAllData({ silent: true, dirOverride: payload.output_dir });
    } catch (err) {
      showToast(err.message || 'Failed to save schedule', 'error');
    } finally {
      setSavingSchedule(false);
    }
  };

  const handleEditSchedule = (sched) => {
    setEditingScheduleId(sched.id);
    const hasCustomCreds = Boolean((sched.db_user && sched.db_user !== 'admin') || sched.has_db_password);
    // If a previous browser autofill saved db_user="admin", leave override unchecked so Update clears it cleanly
    const autofillSuspect = sched.db_user === 'admin';
    setUseCustomDbCreds(autofillSuspect ? false : hasCustomCreds);
    setForm({
      name: sched.name || 'Nightly OpenMRS 3 DB Backup',
      target_mode: sched.target_mode || 'local',
      container_name: sched.container_name || '',
      project_dir: sched.project_dir || '',
      db_name: sched.db_name || 'openmrs',
      db_user: autofillSuspect ? '' : (sched.db_user || ''),
      db_password: '',
      ssh_host: sched.ssh_host || '',
      ssh_port: sched.ssh_port || 22,
      ssh_username: sched.ssh_username || '',
      ssh_password: '',
      ssh_use_sudo: Boolean(sched.ssh_use_sudo),
      output_dir: String(sched.output_dir || '').startsWith('[Local') ? '/home/backup' : (sched.output_dir || '/home/backup'),
      filename_prefix: sched.filename_prefix || 'openmrs-backup',
      file_format: sched.file_format || 'sql.gz',
      retention_count: sched.retention_count ?? 30,
      catch_up_missed: sched.catch_up_missed !== false,
      cron_expr: sched.cron_expr || '0 2 * * *',
      enabled: Boolean(sched.enabled),
    });
    if (sched.container_name || (!autofillSuspect && sched.db_user) || sched.project_dir) {
      setShowAdvancedDb(true);
    }
    if (autofillSuspect || String(sched.output_dir || '').startsWith('[Local')) {
      showToast('Cleared invalid browser-autofilled credentials/folder — click Update Schedule to save.', 'warning');
    }
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };

  const handleToggleSchedule = async (sched) => {
    try {
      const res = await fetch(`/api/server-management/backups/schedules/${sched.id}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json', ...authHeader() },
        body: JSON.stringify({ enabled: !sched.enabled }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(extractErrorMessage(err, 'Failed to toggle schedule'));
      }
      showToast(`${sched.enabled ? 'Paused' : 'Resumed'} schedule "${sched.name}"`, 'success');
      fetchAllData({ silent: true });
    } catch (err) {
      showToast(err.message || 'Could not update schedule', 'error');
    }
  };

  const handleRunScheduleNow = async (sched) => {
    try {
      const res = await fetch(`/api/server-management/backups/schedules/${sched.id}/run-now`, {
        method: 'POST',
        headers: authHeader(),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(extractErrorMessage(data, 'Could not trigger schedule'));
      }
      if (data.skipped_overlapping) {
        showToast(data.message || 'Backup is already running.', 'warning');
      } else {
        showToast(`Triggered backup "${sched.name}"`, 'success');
      }
      if (data.job_id) subscribeToJob(data.job_id);
      fetchAllData({ silent: true });
    } catch (err) {
      showToast(err.message || 'Failed to run scheduled backup', 'error');
    }
  };

  const handleConfirmDeleteSchedule = async () => {
    if (!pendingDeleteSched) return;
    try {
      const res = await fetch(`/api/server-management/backups/schedules/${pendingDeleteSched.id}`, {
        method: 'DELETE',
        headers: authHeader(),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(extractErrorMessage(err, 'Delete failed'));
      }
      showToast(`Deleted schedule "${pendingDeleteSched.name}"`, 'success');
      if (editingScheduleId === pendingDeleteSched.id) {
        setEditingScheduleId(null);
        setForm(defaultConfig());
      }
      fetchAllData({ silent: true });
    } catch (err) {
      showToast(err.message || 'Failed to delete schedule', 'error');
    } finally {
      setPendingDeleteSched(null);
    }
  };

  const handleDownloadBackup = async (filename, dirPath = form.output_dir) => {
    try {
      const url = `/api/server-management/backups/download?output_dir=${encodeURIComponent(
        dirPath || '/home/backup'
      )}&filename=${encodeURIComponent(filename)}`;
      const res = await fetch(url, { headers: authHeader() });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(extractErrorMessage(err, `Download failed (${res.status})`));
      }
      const blob = await res.blob();
      const objUrl = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = objUrl;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(objUrl), 5000);
    } catch (err) {
      showToast(err.message || 'Download failed', 'error');
    }
  };

  const handleConfirmDeleteFile = async () => {
    if (!pendingDeleteFile) return;
    try {
      const res = await fetch('/api/server-management/backups/file', {
        method: 'DELETE',
        headers: { 'Content-Type': 'application/json', ...authHeader() },
        body: JSON.stringify({
          output_dir: form.output_dir || '/home/backup',
          filename: pendingDeleteFile.filename,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(extractErrorMessage(data, 'Delete failed'));
      }
      showToast(`Deleted ${pendingDeleteFile.filename} (${data.freed_human || ''})`, 'success');
      fetchAllData({ silent: true });
    } catch (err) {
      showToast(err.message || 'Failed to delete backup file', 'error');
    } finally {
      setPendingDeleteFile(null);
    }
  };

  const activeSchedCount = schedules.filter((s) => s.enabled).length;
  const dbContainer = envStatus?.db_container;
  const lastBackupResult = jobState?.meta?.backup_result;

  return (
    <div className="space-y-6 w-full">
      <PageHeader
        hero
        accent="sky"
        icon={<HardDrive className="w-5 h-5" />}
        title="OpenMRS 3 Database Backup"
        subtitle="Automate consistent MariaDB/MySQL backups for local Clonezilla hospital deployments or remote SSH servers."
        breadcrumbs={[
          { label: 'Overview', to: '/' },
          { label: 'Server Management', to: '/server-management' },
          { label: 'OpenMRS 3 Database Backup', to: '/server-management/db-backup' },
        ]}
        actions={
          <div className="flex items-center gap-2">
            <Button
              variant="secondary"
              size="sm"
              onClick={() => fetchAllData()}
              loading={loading}
              icon={<RefreshCw className="w-3.5 h-3.5" />}
            >
              Refresh
            </Button>
            {!isViewer && (
              <Button
                variant="primary"
                size="sm"
                onClick={handleBackupNow}
                loading={runningManual}
                icon={<Play className="w-3.5 h-3.5" />}
              >
                Backup Now
              </Button>
            )}
          </div>
        }
      />

      {/* Top KPI Summary */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <MetricCard
          title="OpenMRS 3 Database"
          value={dbContainer?.running ? 'Online' : envStatus?.docker_available ? 'Stopped' : 'Remote'}
          subtitle={dbContainer?.name ? `${dbContainer.name} (${dbContainer.image})` : 'Auto-detects on run'}
          icon={<Database className="w-5 h-5" />}
          accent={dbContainer?.running ? 'emerald' : 'amber'}
        />
        <MetricCard
          title="Active Schedules"
          value={String(activeSchedCount)}
          subtitle={`${schedules.length} total schedule${schedules.length === 1 ? '' : 's'} saved`}
          icon={<Clock className="w-5 h-5" />}
          accent="teal"
        />
        <MetricCard
          title="Saved Backups"
          value={String(backupListing.count || 0)}
          subtitle={`Total size: ${backupListing.total_size_human || '0 B'}`}
          icon={<FileArchive className="w-5 h-5" />}
          accent="teal"
        />
        <MetricCard
          title="Free Disk Space"
          value={backupListing.directory?.free_human || envStatus?.backup_directory?.free_human || '—'}
          subtitle={`Folder: ${form.output_dir || '/home/backup'}`}
          icon={<FolderOpen className="w-5 h-5" />}
          accent="slate"
        />
      </div>

      {/* Live Job Stream Panel */}
      {activeJobId && (
        <div className="space-y-3">
          <JobPanel
            jobId={activeJobId}
            jobState={jobState}
            liveLogs={liveLogs}
            isStreaming={isStreaming}
            onCancel={cancelActiveJob}
            onReset={resetJob}
            title="OpenMRS 3 Database Backup"
            showDownloadButtons={false}
            autoSaveOnComplete={false}
          />
          {jobState?.status === 'completed' && lastBackupResult?.filename && (
            <div className="p-3.5 rounded-xl border border-emerald-200 dark:border-emerald-800/70 bg-emerald-50/70 dark:bg-emerald-950/30 flex flex-wrap items-center justify-between gap-3">
              <div className="text-xs text-emerald-900 dark:text-emerald-200">
                <span className="font-bold">Backup saved:</span>{' '}
                <span className="font-mono">{lastBackupResult.path}</span> ({lastBackupResult.size_human})
              </div>
              <Button
                size="sm"
                variant="primary"
                onClick={() => handleDownloadBackup(lastBackupResult.filename, lastBackupResult.output_dir)}
                icon={<Download className="w-3.5 h-3.5" />}
              >
                Download {lastBackupResult.filename}
              </Button>
            </div>
          )}
        </div>
      )}

      {/* Backup Target + Schedule Configuration Form */}
      <Card>
        <CardHeader className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div>
            <CardTitle className="flex items-center gap-2">
              <Server className="w-4 h-4 text-sky-600 dark:text-sky-400" />
              {editingScheduleId ? 'Edit Automatic Backup Schedule' : 'Backup Configuration & Automatic Schedule'}
            </CardTitle>
            <CardDescription>
              Configure target server, output folder, file format, and schedule. Works automatically on Clonezilla hospital images.
            </CardDescription>
          </div>
          {editingScheduleId && (
            <Button
              size="sm"
              variant="ghost"
              onClick={() => {
                setEditingScheduleId(null);
                setUseCustomDbCreds(false);
                setForm(defaultConfig());
              }}
              icon={<X className="w-3.5 h-3.5" />}
            >
              Cancel Edit
            </Button>
          )}
        </CardHeader>

        <CardContent>
          <form onSubmit={handleSaveSchedule} autoComplete="off" className="space-y-5">
            {/* Row 1: Server Mode + File Format */}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <Select
                id="backup-target-mode"
                label="Server Mode"
                hint="Choose Local when IMNID Hub runs on the same Linux server as OpenMRS 3 (auto-detects Docker), or Remote SSH to back up another hospital server."
                value={form.target_mode}
                onChange={(e) => {
                  updateField('target_mode', e.target.value);
                  setConnTestResult(null);
                }}
                options={TARGET_MODE_OPTIONS}
              />

              <Select
                id="backup-file-format"
                label="Backup File Format"
                hint="Choose compressed .sql.gz (recommended, ~10x smaller) or uncompressed plain .sql."
                value={form.file_format}
                onChange={(e) => updateField('file_format', e.target.value)}
                options={FILE_FORMAT_OPTIONS}
              />
            </div>

            {/* Auto-detection banner for Local mode */}
            {form.target_mode === 'local' && (
              <div className="p-3.5 rounded-xl border border-sky-200/80 dark:border-sky-800/70 bg-sky-50/60 dark:bg-sky-950/25 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
                <div className="flex items-start gap-2.5">
                  <ShieldCheck className="w-4 h-4 text-sky-600 dark:text-sky-400 mt-0.5 shrink-0" />
                  <div className="text-xs text-slate-700 dark:text-slate-300 space-y-0.5">
                    {dbContainer?.running ? (
                      <>
                        <p className="font-semibold text-slate-900 dark:text-white">
                          Auto-detected <span className="font-mono">{dbContainer.name}</span> ({dbContainer.image})
                        </p>
                        <p className="text-slate-600 dark:text-slate-400">
                          Database: <span className="font-mono">{envStatus?.detected_db_name || 'openmrs'}</span>
                          {' · '}Credentials read automatically from container environment (works across hospitals even if DB passwords differ).
                        </p>
                      </>
                    ) : (
                      <>
                        <p className="font-semibold text-amber-800 dark:text-amber-300">
                          Local OpenMRS 3 database container not currently running
                        </p>
                        <p className="text-slate-600 dark:text-slate-400">
                          {envStatus?.docker_error ||
                            'Start openmrs-production or switch to Remote SSH if OpenMRS 3 runs on a separate server.'}
                        </p>
                      </>
                    )}
                  </div>
                </div>
                <Button
                  type="button"
                  size="sm"
                  variant="secondary"
                  onClick={handleTestConnection}
                  loading={testingConn}
                  icon={<Wifi className="w-3.5 h-3.5" />}
                >
                  Test DB Connection
                </Button>
              </div>
            )}

            {/* Remote SSH connection fields */}
            {form.target_mode === 'ssh' && (
              <div className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-900/40 space-y-4">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300">
                    Remote OpenMRS 3 SSH Server
                  </span>
                  <Button
                    type="button"
                    size="sm"
                    variant="secondary"
                    onClick={handleTestConnection}
                    loading={testingConn}
                    icon={<Wifi className="w-3.5 h-3.5" />}
                  >
                    Test SSH &amp; DB
                  </Button>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
                  <TextInput
                    id="backup-ssh-host"
                    label="SSH Host / IP"
                    hint="IP address or hostname of the Linux server running OpenMRS 3."
                    value={form.ssh_host}
                    onChange={(e) => updateField('ssh_host', e.target.value)}
                    placeholder="192.168.1.50"
                  />
                  <TextInput
                    id="backup-ssh-port"
                    label="SSH Port"
                    type="number"
                    value={form.ssh_port}
                    onChange={(e) => updateField('ssh_port', e.target.value)}
                    placeholder="22"
                  />
                  <TextInput
                    id="backup-ssh-user"
                    name="imnid_backup_ssh_user"
                    autoComplete="off"
                    label="SSH Username"
                    value={form.ssh_username}
                    onChange={(e) => updateField('ssh_username', e.target.value)}
                    placeholder="kbrom"
                  />
                  <TextInput
                    id="backup-ssh-pass"
                    name="imnid_backup_ssh_secret"
                    autoComplete="new-password"
                    label="SSH Password"
                    type="password"
                    hint={
                      editingScheduleId
                        ? 'Leave blank to keep the saved encrypted SSH password.'
                        : 'Stored encrypted in the IMNID Hub database.'
                    }
                    value={form.ssh_password}
                    onChange={(e) => updateField('ssh_password', e.target.value)}
                    placeholder={editingScheduleId ? '•••••••• (unchanged)' : 'Enter SSH password'}
                  />
                </div>
                <Checkbox
                  id="backup-ssh-sudo"
                  label="Use sudo for Docker on remote server"
                  tooltip="Enable if the SSH user is not in the remote server's docker group."
                  checked={Boolean(form.ssh_use_sudo)}
                  onChange={(e) => updateField('ssh_use_sudo', e.target.checked)}
                />
              </div>
            )}

            {/* Connection test result banner */}
            {connTestResult && (
              <div
                className={`px-3.5 py-2.5 rounded-xl border text-xs font-medium flex items-center gap-2 ${
                  connTestResult.ok
                    ? 'bg-emerald-50/80 dark:bg-emerald-950/30 border-emerald-200 dark:border-emerald-800/70 text-emerald-800 dark:text-emerald-300'
                    : 'bg-rose-50/80 dark:bg-rose-950/30 border-rose-200 dark:border-rose-800/70 text-rose-800 dark:text-rose-300'
                }`}
              >
                <CheckCircle2 className="w-4 h-4 shrink-0" />
                <span>{connTestResult.detail}</span>
              </div>
            )}

            {/* Output folder, Prefix, Retention */}
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4 items-start">
              <div className="space-y-2">
                <div className="flex items-end gap-2">
                  <div className="flex-1 min-w-0">
                    <TextInput
                      id="backup-output-dir"
                      name="imnid_backup_output_dir"
                      autoComplete="off"
                      mono
                      label="Backup Folder (Server Path)"
                      hint="Real Linux folder path on this server where backups are saved (default: /home/backup). Click Browse to pick a server folder or external drive."
                      value={form.output_dir}
                      onChange={(e) => updateField('output_dir', e.target.value)}
                      placeholder="/home/backup"
                      error={
                        isInvalidOutputDir(form.output_dir)
                          ? 'Enter an absolute server path like /home/backup'
                          : false
                      }
                    />
                  </div>
                  <Button
                    type="button"
                    size="md"
                    variant="secondary"
                    onClick={openServerFolderBrowser}
                    icon={<FolderOpen className="w-4 h-4" />}
                  >
                    Browse
                  </Button>
                </div>
                <div className="flex flex-wrap items-center gap-1.5">
                  {['/home/backup', '/var/lib/imnid-hub/data/exports'].map((preset) => (
                    <button
                      key={preset}
                      type="button"
                      onClick={() => {
                        updateField('output_dir', preset);
                        fetchAllData({ silent: true, dirOverride: preset });
                      }}
                      className={`px-2 py-0.5 rounded-md text-[11px] font-mono border transition-colors cursor-pointer ${
                        form.output_dir === preset
                          ? 'bg-sky-50 dark:bg-sky-950/40 text-sky-700 dark:text-sky-300 border-sky-300 dark:border-sky-700 font-semibold'
                          : 'bg-slate-50 dark:bg-slate-900 text-slate-600 dark:text-slate-400 border-slate-200 dark:border-slate-800 hover:border-sky-300'
                      }`}
                    >
                      {preset}
                    </button>
                  ))}
                </div>
              </div>
              <TextInput
                id="backup-filename-prefix"
                label="Filename Prefix"
                hint="Files are named <prefix>-YYYYMMDD-HHMMSS.sql.gz (or .sql)."
                value={form.filename_prefix}
                onChange={(e) => updateField('filename_prefix', e.target.value)}
                placeholder="openmrs-backup"
              />
              <TextInput
                id="backup-retention"
                label="Keep Last Backups"
                type="number"
                min={0}
                max={3650}
                hint="Automatically deletes older backups matching this prefix after a successful run. Set 0 to keep all."
                value={form.retention_count}
                onChange={(e) => updateField('retention_count', e.target.value)}
                placeholder="30"
              />
            </div>

            {/* Optional Advanced DB Override */}
            <div>
              <button
                type="button"
                onClick={() => setShowAdvancedDb((prev) => !prev)}
                className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-600 dark:text-slate-400 hover:text-sky-600 dark:hover:text-sky-400 transition-colors cursor-pointer"
              >
                {showAdvancedDb ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
                Advanced Container / DB Overrides (Optional — auto-detected by default)
              </button>

              {showAdvancedDb && (
                <div className="mt-3 p-4 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/60 dark:bg-slate-900/40 space-y-3">
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <TextInput
                      id="backup-container-name"
                      name="imnid_backup_container_name"
                      autoComplete="off"
                      label="DB Container Name"
                      hint="Leave blank to auto-detect openmrs-production-db-1."
                      value={form.container_name}
                      onChange={(e) => updateField('container_name', e.target.value)}
                      placeholder="Auto-detect"
                    />
                    <TextInput
                      id="backup-db-name"
                      name="imnid_backup_db_name"
                      autoComplete="off"
                      label="Database Name"
                      value={form.db_name}
                      onChange={(e) => updateField('db_name', e.target.value)}
                      placeholder="openmrs"
                    />
                  </div>
                  <Checkbox
                    id="backup-custom-db-creds"
                    label="Override MariaDB username & password manually"
                    tooltip="Leave unchecked (recommended): IMNID Hub reads MYSQL_USER and MYSQL_PASSWORD automatically from the OpenMRS 3 container, preventing browser password-manager autofill mistakes."
                    checked={useCustomDbCreds}
                    onChange={(e) => {
                      const next = e.target.checked;
                      setUseCustomDbCreds(next);
                      if (!next) {
                        updateField('db_user', '');
                        updateField('db_password', '');
                      }
                    }}
                  />
                  {useCustomDbCreds && (
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
                      <TextInput
                        id="backup-db-user"
                        name="imnid_mariadb_override_user"
                        autoComplete="off"
                        label="MariaDB Username"
                        hint="Usually 'openmrs' or 'root' (NOT your IMNID Hub login username)."
                        value={form.db_user}
                        onChange={(e) => updateField('db_user', e.target.value)}
                        placeholder="openmrs"
                      />
                      <TextInput
                        id="backup-db-password"
                        name="imnid_mariadb_override_secret"
                        autoComplete="new-password"
                        label="MariaDB Password"
                        type="password"
                        hint="Password for the MariaDB/MySQL user inside the container."
                        value={form.db_password}
                        onChange={(e) => updateField('db_password', e.target.value)}
                        placeholder="Enter MariaDB password"
                      />
                    </div>
                  )}
                </div>
              )}
            </div>

            {/* Automatic Schedule Section */}
            <div className="pt-4 border-t border-slate-200/80 dark:border-slate-800 space-y-4">
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-end">
                <TextInput
                  id="backup-schedule-name"
                  label="Schedule Name"
                  hint="Friendly label shown in the automatic backup schedules table."
                  value={form.name}
                  onChange={(e) => updateField('name', e.target.value)}
                  placeholder="Nightly OpenMRS 3 DB Backup"
                />
                <div className="flex flex-wrap items-center gap-5 pb-1">
                  <Checkbox
                    id="backup-catchup"
                    label="Catch up missed backups on startup"
                    tooltip="Recommended for hospital PCs that are turned off overnight: runs any missed backup as soon as IMNID Hub starts."
                    checked={Boolean(form.catch_up_missed)}
                    onChange={(e) => updateField('catch_up_missed', e.target.checked)}
                  />
                  <Checkbox
                    id="backup-enabled"
                    label="Enabled"
                    checked={Boolean(form.enabled)}
                    onChange={(e) => updateField('enabled', e.target.checked)}
                  />
                </div>
              </div>

              <ScheduleBuilder
                idPrefix="db-backup-sched"
                value={form.cron_expr}
                onChange={(expr) => updateField('cron_expr', expr)}
                timezoneLabel="Server Local Time"
              />

              <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  Tip: Click <strong>Backup Now</strong> to test an immediate backup, or <strong>Save Schedule</strong> to run automatically in the background.
                </p>
                <div className="flex items-center gap-2.5">
                  <Button
                    type="button"
                    variant="secondary"
                    disabled={isViewer}
                    loading={runningManual}
                    onClick={handleBackupNow}
                    icon={<Play className="w-3.5 h-3.5" />}
                  >
                    Backup Now (.{form.file_format})
                  </Button>
                  <Button
                    type="submit"
                    variant="primary"
                    disabled={isViewer}
                    loading={savingSchedule}
                    icon={editingScheduleId ? <Edit3 className="w-3.5 h-3.5" /> : <Plus className="w-3.5 h-3.5" />}
                  >
                    {editingScheduleId ? 'Update Schedule' : 'Save Automatic Schedule'}
                  </Button>
                </div>
              </div>
            </div>
          </form>
        </CardContent>
      </Card>

      {/* Configured Backup Schedules Table */}
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Clock className="w-4 h-4 text-sky-600 dark:text-sky-400" />
            Automatic Backup Schedules
          </CardTitle>
          <CardDescription>
            Runs automatically via IMNID Hub&apos;s background service — no manual crontab required.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {schedules.length === 0 ? (
            <div className="py-8 text-center text-sm text-slate-500 dark:text-slate-400">
              No automatic backup schedules configured yet. Use the form above to schedule daily or weekly backups into{' '}
              <span className="font-mono">/home/backup</span>.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="border-b border-slate-200 dark:border-slate-800 text-[11px] uppercase tracking-wider text-slate-500 dark:text-slate-400">
                    <th className="py-2.5 pr-3 font-semibold">Schedule &amp; Target</th>
                    <th className="py-2.5 px-3 font-semibold">Format &amp; Folder</th>
                    <th className="py-2.5 px-3 font-semibold">Frequency</th>
                    <th className="py-2.5 px-3 font-semibold">Cron</th>
                    <th className="py-2.5 px-3 font-semibold">Last Run</th>
                    <th className="py-2.5 px-3 font-semibold">Next Run</th>
                    <th className="py-2.5 pl-3 text-right font-semibold">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800/70">
                  {schedules.map((s) => (
                    <tr key={s.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-900/40">
                      <td className="py-3 pr-3 align-top">
                        <div className="font-semibold text-slate-900 dark:text-white flex items-center gap-2">
                          <span>{s.name}</span>
                          {!s.enabled && <Badge variant="neutral">Paused</Badge>}
                        </div>
                        <div className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
                          {s.target_mode === 'ssh'
                            ? `SSH: ${s.ssh_username}@${s.ssh_host}:${s.ssh_port}`
                            : `Local Docker (${s.container_name || 'Auto-detect'})`}
                          {s.catch_up_missed ? ' · Catch-up ON' : ''}
                        </div>
                      </td>
                      <td className="py-3 px-3 align-top">
                        <div className="flex items-center gap-1.5">
                          <Badge variant={s.file_format === 'sql.gz' ? 'info' : 'neutral'}>.{s.file_format}</Badge>
                          <span className="text-[11px] text-slate-500 dark:text-slate-400">
                            {s.retention_count > 0 ? `Keep ${s.retention_count}` : 'Keep all'}
                          </span>
                        </div>
                        <div className="text-[11px] font-mono text-slate-500 dark:text-slate-400 mt-0.5 truncate max-w-[200px]" title={s.output_dir}>
                          {String(s.output_dir || '').startsWith('[Local') ? (
                            <span className="inline-flex items-center gap-1 text-amber-600 dark:text-amber-400 font-semibold">
                              <AlertTriangle className="w-3 h-3 shrink-0" />
                              Invalid path — click Edit
                            </span>
                          ) : (
                            s.output_dir
                          )}
                        </div>
                      </td>
                      <td className="py-3 px-3 align-top text-slate-700 dark:text-slate-300">
                        {describeCronExpression(s.cron_expr)}
                      </td>
                      <td className="py-3 px-3 align-top font-mono text-[11px] text-slate-500 dark:text-slate-400 whitespace-nowrap">
                        {s.cron_expr}
                      </td>
                      <td className="py-3 px-3 align-top">
                        {s.last_run_at ? (
                          <div className="space-y-1">
                            <div className="text-slate-700 dark:text-slate-300 whitespace-nowrap">
                              {formatScheduleTimestamp(s.last_run_at)}
                            </div>
                            <div className="flex items-center gap-1.5">
                              <StatusBadge status={s.last_status || 'submitted'} />
                              {s.last_backup_size_human && (
                                <span className="text-[11px] text-slate-500">{s.last_backup_size_human}</span>
                              )}
                              {s.last_job_id && (
                                <Link
                                  to={`/jobs?job=${s.last_job_id}`}
                                  className="text-[11px] font-medium text-sky-600 dark:text-sky-400 hover:underline"
                                >
                                  Logs
                                </Link>
                              )}
                            </div>
                          </div>
                        ) : (
                          <span className="text-slate-400">Never</span>
                        )}
                      </td>
                      <td className="py-3 px-3 align-top text-slate-600 dark:text-slate-300 whitespace-nowrap">
                        {s.enabled && s.next_run_at ? formatScheduleTimestamp(s.next_run_at) : '—'}
                      </td>
                      <td className="py-3 pl-3 align-top text-right whitespace-nowrap">
                        {!isViewer && (
                          <div className="inline-flex items-center gap-1">
                            <Button
                              size="sm"
                              variant="secondary"
                              onClick={() => handleRunScheduleNow(s)}
                              title="Run Backup Now"
                              icon={<Play className="w-3 h-3" />}
                            >
                              Run
                            </Button>
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() => handleEditSchedule(s)}
                              title="Edit Schedule"
                            >
                              <Edit3 className="w-3.5 h-3.5" />
                            </Button>
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() => handleToggleSchedule(s)}
                              title={s.enabled ? 'Pause Schedule' : 'Resume Schedule'}
                            >
                              {s.enabled ? (
                                <PauseCircle className="w-3.5 h-3.5 text-amber-500" />
                              ) : (
                                <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500" />
                              )}
                            </Button>
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() => setPendingDeleteSched(s)}
                              title="Delete Schedule"
                            >
                              <Trash2 className="w-3.5 h-3.5 text-rose-500" />
                            </Button>
                          </div>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Saved Backup Files Table */}
      <Card>
        <CardHeader className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
          <div>
            <CardTitle className="flex items-center gap-2">
              <FolderOpen className="w-4 h-4 text-sky-600 dark:text-sky-400" />
              Saved Backups in <span className="font-mono text-sm">{backupListing.output_dir || form.output_dir}</span>
            </CardTitle>
            <CardDescription>
              Download backup files to an external USB drive or remove old manual dumps.
            </CardDescription>
          </div>
          <Button
            size="sm"
            variant="secondary"
            onClick={() => fetchAllData({ silent: false })}
            icon={<RefreshCw className="w-3.5 h-3.5" />}
          >
            Refresh Folder
          </Button>
        </CardHeader>
        <CardContent>
          {(backupListing.files || []).length === 0 ? (
            <div className="py-8 text-center text-sm text-slate-500 dark:text-slate-400">
              No <span className="font-mono">.sql</span> or <span className="font-mono">.sql.gz</span> backups found in{' '}
              <span className="font-mono">{backupListing.output_dir || form.output_dir}</span> yet.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="border-b border-slate-200 dark:border-slate-800 text-[11px] uppercase tracking-wider text-slate-500 dark:text-slate-400">
                    <th className="py-2.5 pr-3 font-semibold">Filename</th>
                    <th className="py-2.5 px-3 font-semibold">Format</th>
                    <th className="py-2.5 px-3 font-semibold">Size</th>
                    <th className="py-2.5 px-3 font-semibold">Created / Modified</th>
                    <th className="py-2.5 pl-3 text-right font-semibold">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800/70">
                  {(backupListing.files || []).map((f) => (
                    <tr key={f.filename} className="hover:bg-slate-50/70 dark:hover:bg-slate-900/40">
                      <td className="py-2.5 pr-3 font-mono font-medium text-slate-900 dark:text-white flex items-center gap-2">
                        {f.file_format === 'sql.gz' ? (
                          <FileArchive className="w-3.5 h-3.5 text-sky-500 shrink-0" />
                        ) : (
                          <FileCode2 className="w-3.5 h-3.5 text-slate-400 shrink-0" />
                        )}
                        <span>{f.filename}</span>
                      </td>
                      <td className="py-2.5 px-3">
                        <Badge variant={f.file_format === 'sql.gz' ? 'info' : 'neutral'}>.{f.file_format}</Badge>
                      </td>
                      <td className="py-2.5 px-3 text-slate-700 dark:text-slate-300 whitespace-nowrap">
                        {f.size_human}
                      </td>
                      <td className="py-2.5 px-3 text-slate-600 dark:text-slate-400 whitespace-nowrap">
                        {formatScheduleTimestamp(f.modified_at)}
                      </td>
                      <td className="py-2.5 pl-3 text-right whitespace-nowrap">
                        <div className="inline-flex items-center gap-1.5">
                          <Button
                            size="sm"
                            variant="secondary"
                            onClick={() => handleDownloadBackup(f.filename, backupListing.output_dir)}
                            icon={<Download className="w-3 h-3" />}
                          >
                            Download
                          </Button>
                          {!isViewer && (
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() => setPendingDeleteFile(f)}
                              title="Delete Backup File"
                            >
                              <Trash2 className="w-3.5 h-3.5 text-rose-500" />
                            </Button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Server Folder Browser Modal */}
      <Modal
        isOpen={folderModalOpen}
        onClose={() => setFolderModalOpen(false)}
        title="Select Server Backup Folder"
        size="md"
      >
        <div className="space-y-3">
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Browse real directories on the Linux server (including external drives under <span className="font-mono">/media</span> or <span className="font-mono">/mnt</span>).
          </p>

          {/* Quick Shortcuts */}
          {folderBrowser.shortcuts.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {folderBrowser.shortcuts.map((sc) => (
                <button
                  key={sc.path}
                  type="button"
                  onClick={() => loadServerDirectory(sc.path)}
                  className="px-2.5 py-1 rounded-lg text-[11px] font-medium bg-slate-100 dark:bg-slate-800 hover:bg-sky-50 dark:hover:bg-sky-950/40 text-slate-700 dark:text-slate-300 border border-slate-200 dark:border-slate-700 transition-colors cursor-pointer"
                >
                  {sc.label}
                </button>
              ))}
            </div>
          )}

          {/* Current path bar */}
          <div className="flex items-center justify-between gap-2 p-2.5 rounded-lg bg-slate-50 dark:bg-slate-900 border border-slate-200 dark:border-slate-800">
            <span className="font-mono text-xs font-semibold text-slate-800 dark:text-slate-200 truncate">
              {folderBrowser.current_path}
            </span>
            {folderBrowser.parent_path && (
              <Button
                type="button"
                size="sm"
                variant="ghost"
                onClick={() => loadServerDirectory(folderBrowser.parent_path)}
                icon={<FolderUp className="w-3.5 h-3.5" />}
              >
                Up
              </Button>
            )}
          </div>

          {folderBrowser.error && (
            <p className="text-xs text-rose-600 dark:text-rose-400">{folderBrowser.error}</p>
          )}

          {/* Directory list */}
          <div className="max-h-60 overflow-y-auto divide-y divide-slate-100 dark:divide-slate-800 border border-slate-200 dark:border-slate-800 rounded-xl">
            {folderBrowser.loading ? (
              <div className="py-8 text-center text-xs text-slate-400">Loading server folders...</div>
            ) : folderBrowser.directories.length === 0 ? (
              <div className="py-6 text-center text-xs text-slate-400">No subfolders inside this directory.</div>
            ) : (
              folderBrowser.directories.map((d) => (
                <button
                  key={d.path}
                  type="button"
                  onClick={() => loadServerDirectory(d.path)}
                  className="w-full px-3 py-2 text-left flex items-center justify-between gap-2 hover:bg-slate-50 dark:hover:bg-slate-800/70 transition-colors cursor-pointer"
                >
                  <span className="flex items-center gap-2 text-xs font-mono text-slate-800 dark:text-slate-200 truncate">
                    <FolderOpen className="w-3.5 h-3.5 text-sky-500 shrink-0" />
                    {d.name}
                  </span>
                  <ChevronRight className="w-3.5 h-3.5 text-slate-400 shrink-0" />
                </button>
              ))
            )}
          </div>

          <div className="flex items-center justify-end gap-2 pt-2">
            <Button type="button" size="sm" variant="ghost" onClick={() => setFolderModalOpen(false)}>
              Cancel
            </Button>
            <Button
              type="button"
              size="sm"
              variant="primary"
              onClick={() => {
                updateField('output_dir', folderBrowser.current_path);
                setFolderModalOpen(false);
                fetchAllData({ silent: true, dirOverride: folderBrowser.current_path });
              }}
            >
              Use {folderBrowser.current_path}
            </Button>
          </div>
        </div>
      </Modal>

      {/* Delete Schedule Confirm */}
      <ConfirmDialog
        isOpen={Boolean(pendingDeleteSched)}
        onClose={() => setPendingDeleteSched(null)}
        onConfirm={handleConfirmDeleteSchedule}
        title="Delete Backup Schedule"
        message={`Remove automatic backup schedule "${pendingDeleteSched?.name || ''}"? Existing backup files in ${pendingDeleteSched?.output_dir || '/home/backup'} will NOT be deleted.`}
        confirmLabel="Delete Schedule"
        variant="danger"
      />

      {/* Delete File Confirm */}
      <ConfirmDialog
        isOpen={Boolean(pendingDeleteFile)}
        onClose={() => setPendingDeleteFile(null)}
        onConfirm={handleConfirmDeleteFile}
        title="Delete Backup File"
        message={`Permanently delete "${pendingDeleteFile?.filename || ''}" (${pendingDeleteFile?.size_human || ''}) from ${backupListing.output_dir || form.output_dir}?`}
        confirmLabel="Delete File"
        variant="danger"
      />
    </div>
  );
};

export default DbBackupPage;
