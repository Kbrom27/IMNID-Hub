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
  FileArchive,
  FileCode2,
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
  FormSection,
  AdvancedOptionsPanel,
  ScheduleBuilder,
  describeCronExpression,
  formatScheduleTimestamp,
} from '../../ui';
import { HostDirectoryInput, validateHostDirectoryPath } from './HostFolderBrowserModal';
import { useAuth } from '../../context/AuthContext';
import { useToast } from '../../ui/ToastProvider';
import { useDataManagementJob } from '../data-management/useDataManagementJob';
import { extractErrorMessage } from '../../utils/errors';

const EMR_SYSTEM_OPTIONS = [
  { value: 'openmrs3', label: 'OpenMRS 3 (Docker MariaDB / MySQL)' },
  { value: 'bahmni', label: 'Bahmni 0.93 / 2.x (CentOS Bare-Metal or Docker MySQL)' },
];

const BAHMNI_DEPLOYMENT_OPTIONS = [
  { value: 'auto', label: 'Auto-detect (Bare-Metal MySQL or Docker)' },
  { value: 'bare_metal', label: 'CentOS / Linux Bare-Metal MySQL (openmrs-runtime.properties)' },
  { value: 'docker', label: 'Bahmni Docker (openmrsdb container)' },
];

const FILE_FORMAT_OPTIONS = [
  { value: 'sql.gz', label: 'Compressed SQL (.sql.gz — Recommended, ~10x smaller)' },
  { value: 'sql', label: 'Plain SQL (.sql — Uncompressed)' },
];

const TARGET_MODE_OPTIONS = [
  { value: 'local', label: 'Local Server (Same Machine)' },
  { value: 'ssh', label: 'Remote Linux Server (via SSH)' },
];

const defaultConfig = (emrSystem = 'openmrs3') => ({
  name: emrSystem === 'bahmni' ? 'Nightly Bahmni DB Backup' : 'Nightly OpenMRS 3 DB Backup',
  emr_system: emrSystem,
  deployment_type: emrSystem === 'bahmni' ? 'auto' : 'docker',
  target_mode: emrSystem === 'bahmni' ? 'ssh' : 'local',
  use_vault_ssh: emrSystem === 'bahmni',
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
  filename_prefix: emrSystem === 'bahmni' ? 'bahmni-backup' : 'openmrs-backup',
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

  const [form, setForm] = useState(() => defaultConfig('openmrs3'));
  const [envStatus, setEnvStatus] = useState(null);
  const [bahmniVault, setBahmniVault] = useState({ configured: false, host: '', port: 22, username: '' });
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

  const refreshRef = useRef(null);
  const liveJobRef = useRef(null);
  const checkedActiveJobRef = useRef(false);
  const userEditedDirRef = useRef(false);
  const authHeaderRef = useRef(authHeader);
  authHeaderRef.current = authHeader;
  const outputDirRef = useRef(form.output_dir);
  outputDirRef.current = form.output_dir;
  const emrRef = useRef(form.emr_system);
  emrRef.current = form.emr_system;

  const fetchAllData = useCallback(
    async ({ silent = false, dirOverride = null, emrOverride = null } = {}) => {
      if (!silent) setLoading(true);
      const rawDir = String(dirOverride ?? outputDirRef.current ?? '').trim();
      const targetDir = rawDir.toLowerCase().startsWith('[local') ? '' : rawDir;
      const targetEmr = emrOverride ?? emrRef.current ?? 'openmrs3';
      const hdrs = authHeaderRef.current ? authHeaderRef.current() : {};
      try {
        const dirParam = targetDir ? `output_dir=${encodeURIComponent(targetDir)}&` : '';
        const filesQuery = targetDir ? `?output_dir=${encodeURIComponent(targetDir)}` : '';
        const [statusRes, schedRes, filesRes, vaultRes] = await Promise.all([
          fetch(
            `/api/server-management/openmrs/status?${dirParam}emr_system=${encodeURIComponent(targetEmr)}`,
            { headers: hdrs }
          ),
          fetch('/api/server-management/backups/schedules', { headers: hdrs }),
          fetch(`/api/server-management/backups/files${filesQuery}`, {
            headers: hdrs,
          }),
          fetch('/api/server-management/vault/bahmni-ssh', { headers: hdrs }),
        ]);
        let nextDefaultDir = null;
        if (statusRes.ok) {
          const statusData = await statusRes.json();
          setEnvStatus(statusData);
          const hostDefault = statusData?.host_info?.default_backup_dir;
          if (
            hostDefault &&
            !userEditedDirRef.current &&
            !dirOverride &&
            outputDirRef.current === '/home/backup' &&
            hostDefault !== '/home/backup'
          ) {
            nextDefaultDir = hostDefault;
            outputDirRef.current = hostDefault;
            setForm((prev) =>
              prev.output_dir === '/home/backup' ? { ...prev, output_dir: hostDefault } : prev
            );
          }
        }
        if (schedRes.ok) {
          const sData = await schedRes.json();
          setSchedules(sData.schedules || []);
        }
        if (nextDefaultDir) {
          const filesRes2 = await fetch(
            `/api/server-management/backups/files?output_dir=${encodeURIComponent(nextDefaultDir)}`,
            { headers: hdrs }
          );
          if (filesRes2.ok) {
            setBackupListing(await filesRes2.json());
          }
        } else if (filesRes.ok) {
          setBackupListing(await filesRes.json());
        }
        if (vaultRes.ok) {
          setBahmniVault(await vaultRes.json());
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
    if (checkedActiveJobRef.current || activeJobId) return;
    checkedActiveJobRef.current = true;
    let cancelled = false;
    const attachActiveBackup = async () => {
      try {
        const hdrs = authHeaderRef.current ? authHeaderRef.current() : {};
        const res = await fetch('/api/jobs?limit=5&module=server_management', { headers: hdrs });
        if (!res?.ok || typeof res.json !== 'function') return;
        const data = await res.json().catch(() => ({}));
        const running = (data?.jobs || []).find(
          (j) =>
            (j.action === 'openmrs3_db_backup' || j.action === 'bahmni_db_backup') &&
            (j.status === 'running' || j.status === 'pending')
        );
        if (!cancelled && running?.id) {
          subscribeToJob(running.id);
        }
      } catch {
        // Ignore background auto-attach errors
      }
    };
    attachActiveBackup();
    return () => {
      cancelled = true;
    };
  }, [activeJobId, subscribeToJob]);

  useEffect(() => {
    if (activeJobId && liveJobRef.current && typeof liveJobRef.current.scrollIntoView === 'function') {
      liveJobRef.current.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  }, [activeJobId]);

  useEffect(() => {
    if (jobState?.status === 'completed' || jobState?.status === 'failed' || jobState?.status === 'canceled') {
      refreshRef.current?.();
    }
  }, [jobState?.status]);

  const updateField = (key, value) => {
    setForm((prev) => ({ ...prev, [key]: value }));
  };

  const handleEmrSystemChange = (nextEmr) => {
    setConnTestResult(null);
    setForm((prev) => {
      const isDefaultName =
        prev.name === 'Nightly OpenMRS 3 DB Backup' || prev.name === 'Nightly Bahmni DB Backup';
      const isDefaultPrefix =
        prev.filename_prefix === 'openmrs-backup' || prev.filename_prefix === 'bahmni-backup';
      return {
        ...prev,
        emr_system: nextEmr,
        deployment_type: nextEmr === 'bahmni' ? 'auto' : 'docker',
        target_mode: nextEmr === 'bahmni' && bahmniVault?.configured ? 'ssh' : prev.target_mode,
        use_vault_ssh: nextEmr === 'bahmni' && Boolean(bahmniVault?.configured),
        name: isDefaultName
          ? nextEmr === 'bahmni'
            ? 'Nightly Bahmni DB Backup'
            : 'Nightly OpenMRS 3 DB Backup'
          : prev.name,
        filename_prefix: isDefaultPrefix
          ? nextEmr === 'bahmni'
            ? 'bahmni-backup'
            : 'openmrs-backup'
          : prev.filename_prefix,
      };
    });
    fetchAllData({ silent: true, emrOverride: nextEmr });
  };

  const hostInfo = envStatus?.host_info || null;
  const defaultHostBackupDir = hostInfo?.default_backup_dir || '/home/backup';
  const hostPresets =
    Array.isArray(hostInfo?.presets) && hostInfo.presets.length > 0
      ? hostInfo.presets
      : [
          { label: '/home/backup', path: '/home/backup' },
          { label: 'IMNID Exports', path: '/var/lib/imnid-hub/data/exports' },
        ];

  const isAdvancedDbModified = Boolean(
    form.container_name.trim() ||
      (form.db_name.trim() && form.db_name.trim() !== 'openmrs') ||
      useCustomDbCreds
  );

  const buildTargetPayload = () => ({
    emr_system: form.emr_system,
    deployment_type: form.emr_system === 'bahmni' ? form.deployment_type : 'docker',
    target_mode: form.target_mode,
    use_vault_ssh: Boolean(form.target_mode === 'ssh' && form.emr_system === 'bahmni' && form.use_vault_ssh),
    container_name: form.container_name.trim(),
    project_dir: form.project_dir.trim(),
    db_name: form.db_name.trim() || 'openmrs',
    db_user: useCustomDbCreds ? form.db_user.trim() : '',
    db_password: useCustomDbCreds ? form.db_password : '',
    ssh_host: form.ssh_host.trim(),
    ssh_port: Number(form.ssh_port || 22),
    ssh_username: form.ssh_username.trim(),
    ssh_password: form.ssh_password,
    ssh_use_sudo: Boolean(form.ssh_use_sudo),
  });

  const handleTestConnection = async () => {
    setTestingConn(true);
    setConnTestResult(null);
    try {
      const res = await fetch('/api/server-management/openmrs/test-connection', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeader() },
        body: JSON.stringify(buildTargetPayload()),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(extractErrorMessage(data, `Connection test failed (${res.status})`));
      }
      setConnTestResult(data);
      if (data.ok) {
        showToast(data.detail || 'Database connection verified.', 'success');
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
    const check = validateHostDirectoryPath(form.output_dir, hostInfo);
    if (!check.valid) {
      showToast(check.error, 'error');
      return;
    }
    setRunningManual(true);
    try {
      const res = await fetch('/api/server-management/backups/run', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeader() },
        body: JSON.stringify({
          ...buildTargetPayload(),
          output_dir: check.normalized,
          filename_prefix: form.filename_prefix,
          file_format: form.file_format,
          retention_count: Math.max(0, Number(form.retention_count || 0)),
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(extractErrorMessage(data, `Backup failed to start (${res.status})`));
      }
      const emrName = form.emr_system === 'bahmni' ? 'Bahmni' : 'OpenMRS 3';
      showToast(`Started ${emrName} backup (.${data.file_format}) -> ${data.output_dir}`, 'success');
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
    const check = validateHostDirectoryPath(form.output_dir, hostInfo);
    if (!check.valid) {
      showToast(check.error, 'error');
      return;
    }
    setSavingSchedule(true);
    try {
      const targetPart = buildTargetPayload();
      const payload = {
        ...targetPart,
        name: form.name.trim(),
        ...(useCustomDbCreds && form.db_password ? { db_password: form.db_password } : {}),
        ...(editingScheduleId && !useCustomDbCreds ? { clear_db_credentials: true } : {}),
        ...(form.ssh_password ? { ssh_password: form.ssh_password } : {}),
        output_dir: check.normalized || defaultHostBackupDir,
        filename_prefix: form.filename_prefix.trim() || (form.emr_system === 'bahmni' ? 'bahmni-backup' : 'openmrs-backup'),
        file_format: form.file_format,
        retention_count: Math.max(0, Number(form.retention_count || 0)),
        catch_up_missed: Boolean(form.catch_up_missed),
        cron_expr: form.cron_expr,
        enabled: Boolean(form.enabled),
      };
      if (!useCustomDbCreds || !form.db_password) delete payload.db_password;
      if (!form.ssh_password) delete payload.ssh_password;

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
    const autofillSuspect = sched.db_user === 'admin';
    setUseCustomDbCreds(autofillSuspect ? false : hasCustomCreds);
    const emr = sched.emr_system || 'openmrs3';
    setForm({
      name: sched.name || (emr === 'bahmni' ? 'Nightly Bahmni DB Backup' : 'Nightly OpenMRS 3 DB Backup'),
      emr_system: emr,
      deployment_type: sched.deployment_type || (emr === 'bahmni' ? 'auto' : 'docker'),
      target_mode: sched.target_mode || 'local',
      use_vault_ssh: Boolean(sched.use_vault_ssh),
      container_name: sched.container_name || '',
      project_dir: sched.project_dir || '',
      db_name: sched.db_name || 'openmrs',
      db_user: autofillSuspect ? '' : sched.db_user || '',
      db_password: '',
      ssh_host: sched.ssh_host || '',
      ssh_port: sched.ssh_port || 22,
      ssh_username: sched.ssh_username || '',
      ssh_password: '',
      ssh_use_sudo: Boolean(sched.ssh_use_sudo),
      output_dir: String(sched.output_dir || '').toLowerCase().startsWith('[local')
        ? defaultHostBackupDir
        : sched.output_dir || defaultHostBackupDir,
      filename_prefix: sched.filename_prefix || (emr === 'bahmni' ? 'bahmni-backup' : 'openmrs-backup'),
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
        setForm({ ...defaultConfig('openmrs3'), output_dir: defaultHostBackupDir });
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
        dirPath || defaultHostBackupDir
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
          output_dir: backupListing.output_dir || form.output_dir || defaultHostBackupDir,
          filename: pendingDeleteFile.filename,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(extractErrorMessage(data, 'Delete failed'));
      }
      showToast(
        data.already_missing
          ? `Removed ${pendingDeleteFile.filename} (file was already deleted from disk)`
          : `Deleted ${pendingDeleteFile.filename}${data.freed_human ? ` (${data.freed_human})` : ''}`,
        'success'
      );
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
  const emrLabel = form.emr_system === 'bahmni' ? 'Bahmni' : 'OpenMRS 3';

  return (
    <div className="space-y-6 w-full">
      <PageHeader
        hero
        accent="sky"
        icon={<HardDrive className="w-5 h-5" />}
        title="Database Backup"
        subtitle="Automate consistent MariaDB / MySQL backups for OpenMRS 3 and Bahmni (Local or Remote SSH)."
        breadcrumbs={[
          { label: 'Overview', to: '/' },
          { label: 'Server Management', to: '/server-management' },
          { label: 'Database Backup', to: '/server-management/db-backup' },
        ]}
        actions={
          <div className="flex flex-wrap items-center gap-2">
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
          title={`${emrLabel} Database`}
          value={
            form.target_mode === 'ssh'
              ? 'Remote SSH'
              : envStatus?.effective_deployment === 'bare_metal' && envStatus?.bare_metal_ready
              ? 'Host MySQL'
              : dbContainer?.running
              ? 'Online'
              : envStatus?.docker_available
              ? 'Stopped'
              : 'Remote'
          }
          subtitle={
            form.target_mode === 'ssh'
              ? form.use_vault_ssh && bahmniVault?.configured
                ? `Vault: ${bahmniVault.username}@${bahmniVault.host}`
                : form.ssh_host || 'Configure SSH target below'
              : dbContainer?.name
              ? `${dbContainer.name} (${dbContainer.image})`
              : envStatus?.bare_metal_properties_file || 'Auto-detects on run'
          }
          icon={<Database className="w-5 h-5" />}
          accent={dbContainer?.running || envStatus?.bare_metal_ready || form.target_mode === 'ssh' ? 'emerald' : 'amber'}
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
          subtitle={`Folder: ${form.output_dir || defaultHostBackupDir}`}
          icon={<FolderOpen className="w-5 h-5" />}
          accent="slate"
        />
      </div>

      {/* Live Job Stream Panel */}
      {activeJobId && (
        <div ref={liveJobRef} className="space-y-3 scroll-mt-4">
          <JobPanel
            jobId={activeJobId}
            jobState={jobState}
            liveLogs={liveLogs}
            isStreaming={isStreaming}
            onCancel={cancelActiveJob}
            onReset={resetJob}
            title={`${emrLabel} Database Backup`}
            showDownloadButtons={false}
            autoSaveOnComplete={false}
            allowResume={false}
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
              Configure OpenMRS 3 or Bahmni target server, output folder, file format, and schedule.
            </CardDescription>
          </div>
          {editingScheduleId && (
            <Button
              size="sm"
              variant="ghost"
              onClick={() => {
                setEditingScheduleId(null);
                setUseCustomDbCreds(false);
                setForm({ ...defaultConfig('openmrs3'), output_dir: defaultHostBackupDir });
              }}
              icon={<X className="w-3.5 h-3.5" />}
            >
              Cancel Edit
            </Button>
          )}
        </CardHeader>

        <CardContent>
          <form onSubmit={handleSaveSchedule} autoComplete="off" className="space-y-5">
            {/* Step 1: Target EMR Database */}
            <FormSection step="1" title="Target EMR Database">
              <div className={`grid grid-cols-1 ${form.emr_system === 'bahmni' ? 'md:grid-cols-2' : 'md:grid-cols-3'} gap-4 items-start`}>
                <Select
                  id="backup-emr-system"
                  label="EMR System"
                  hint="Choose OpenMRS 3 (Docker MariaDB) or Bahmni 0.93 / 2.x (CentOS bare-metal MySQL or Docker)."
                  value={form.emr_system}
                  onChange={(e) => handleEmrSystemChange(e.target.value)}
                  options={EMR_SYSTEM_OPTIONS}
                />

                {form.emr_system === 'bahmni' && (
                  <Select
                    id="backup-bahmni-deployment"
                    label="Bahmni Deployment"
                    hint="CentOS 7 Bahmni 0.93 runs native host MySQL/MariaDB (Bare-Metal); newer setups may run Docker (openmrsdb). Auto-detect handles both."
                    value={form.deployment_type}
                    onChange={(e) => updateField('deployment_type', e.target.value)}
                    options={BAHMNI_DEPLOYMENT_OPTIONS}
                  />
                )}

                <Select
                  id="backup-target-mode"
                  label="Server Location"
                  hint="Local when IMNID Hub runs on the same Linux server as the EMR, or Remote SSH for another server on the network."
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
                      {form.emr_system === 'bahmni' && envStatus?.effective_deployment === 'bare_metal' ? (
                        <>
                          <p className="font-semibold text-slate-900 dark:text-white">
                            Bahmni Bare-Metal MySQL Mode ({envStatus?.bare_metal_ready ? 'mysqldump Ready' : 'Not Detected Locally'})
                          </p>
                          <p className="text-slate-600 dark:text-slate-400">
                            {envStatus?.bare_metal_properties_file
                              ? `Auto-reads credentials from ${envStatus.bare_metal_properties_file}.`
                              : 'If Bahmni runs on a separate CentOS 7 server, switch Server Location to Remote SSH.'}
                          </p>
                        </>
                      ) : dbContainer?.running ? (
                        <>
                          <p className="font-semibold text-slate-900 dark:text-white">
                            Auto-detected <span className="font-mono">{dbContainer.name}</span> ({dbContainer.image})
                          </p>
                          <p className="text-slate-600 dark:text-slate-400">
                            Database: <span className="font-mono">{envStatus?.detected_db_name || 'openmrs'}</span>
                            {' · '}Credentials read automatically from container environment.
                          </p>
                        </>
                      ) : (
                        <>
                          <p className="font-semibold text-amber-800 dark:text-amber-300">
                            Local {emrLabel} database not currently detected
                          </p>
                          <p className="text-slate-600 dark:text-slate-400">
                            {envStatus?.docker_error ||
                              `Start ${emrLabel} locally or switch Server Location to Remote SSH if ${emrLabel} runs on another server.`}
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
                <div className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/50 space-y-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300">
                      Remote {emrLabel} SSH Server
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

                  {form.emr_system === 'bahmni' && bahmniVault?.configured && (
                    <div className="p-3 rounded-lg bg-sky-50/70 dark:bg-sky-950/30 border border-sky-200/80 dark:border-sky-800/60">
                      <Checkbox
                        id="backup-use-vault-ssh"
                        label={`Use saved Bahmni SSH connection from Settings (${bahmniVault.username}@${bahmniVault.host}:${bahmniVault.port})`}
                        tooltip="Automatically reuses the encrypted Bahmni Server (SSH) credentials saved under Settings & Connections."
                        checked={Boolean(form.use_vault_ssh)}
                        onChange={(e) => updateField('use_vault_ssh', e.target.checked)}
                      />
                    </div>
                  )}

                  {!(form.emr_system === 'bahmni' && form.use_vault_ssh && bahmniVault?.configured) && (
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                      <TextInput
                        id="backup-ssh-host"
                        name="imnid_backup_ssh_host"
                        autoComplete="off"
                        label="SSH Host / IP"
                        hint={`IP address or hostname of the Linux server running ${emrLabel}.`}
                        value={form.ssh_host}
                        onChange={(e) => updateField('ssh_host', e.target.value)}
                        placeholder="172.16.75.128"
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
                        placeholder="root"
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
                  )}

                  <Checkbox
                    id="backup-ssh-sudo"
                    label="Use sudo on remote server"
                    tooltip="Enable if the SSH user needs sudo to access Docker or /etc/openmrs/openmrs-runtime.properties."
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

              {/* Optional Advanced DB Overrides */}
              <AdvancedOptionsPanel
                title="Advanced Container & Database Overrides"
                hint="Optional overrides for Docker container name, database name, or manual MySQL/MariaDB credentials. Leave defaults for automatic detection."
                isOpen={showAdvancedDb}
                onToggle={setShowAdvancedDb}
                isModified={isAdvancedDbModified}
                onReset={() => {
                  updateField('container_name', '');
                  updateField('db_name', 'openmrs');
                  setUseCustomDbCreds(false);
                  updateField('db_user', '');
                  updateField('db_password', '');
                }}
                summaryChips={[
                  {
                    label: 'Container',
                    value: form.container_name.trim() || 'Auto-detect',
                    modified: Boolean(form.container_name.trim()),
                  },
                  {
                    label: 'Database',
                    value: form.db_name.trim() || 'openmrs',
                    modified: Boolean(form.db_name.trim() && form.db_name.trim() !== 'openmrs'),
                  },
                  {
                    label: 'Credentials',
                    value: useCustomDbCreds ? form.db_user.trim() || 'Custom' : 'Auto',
                    modified: useCustomDbCreds,
                  },
                ]}
              >
                <div className="space-y-4">
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <TextInput
                      id="backup-container-name"
                      name="imnid_backup_container_name"
                      autoComplete="off"
                      label="DB Container Name"
                      hint="For Docker deployments only. Leave blank to auto-detect (e.g. openmrs-production-db-1 or openmrsdb)."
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
                    label="Override MySQL / MariaDB username & password manually"
                    tooltip="Leave unchecked (recommended): IMNID Hub auto-reads DB credentials from the container or Bahmni openmrs-runtime.properties."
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
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-1">
                      <TextInput
                        id="backup-db-user"
                        name="imnid_mariadb_override_user"
                        autoComplete="off"
                        label="Database Username"
                        hint="Usually 'openmrs', 'openmrs-user', or 'root' (NOT your IMNID Hub login username)."
                        value={form.db_user}
                        onChange={(e) => updateField('db_user', e.target.value)}
                        placeholder="openmrs"
                      />
                      <TextInput
                        id="backup-db-password"
                        name="imnid_mariadb_override_secret"
                        autoComplete="new-password"
                        label="Database Password"
                        type="password"
                        hint="Password for the MySQL / MariaDB user."
                        value={form.db_password}
                        onChange={(e) => updateField('db_password', e.target.value)}
                        placeholder="Enter database password"
                      />
                    </div>
                  )}
                </div>
              </AdvancedOptionsPanel>
            </FormSection>

            {/* Step 2: Backup Destination & Retention */}
            <FormSection step="2" title="Backup Destination & Retention">
              <HostDirectoryInput
                id="backup-output-dir"
                name="imnid_backup_output_dir"
                label="Backup Folder"
                tooltip={`Any writable directory on the computer where IMNID Hub is installed${
                  hostInfo?.hostname ? ` (${hostInfo.hostname}, ${hostInfo.os_label})` : ''
                }. Click Browse Local... to navigate to any folder or type a full path.`}
                value={form.output_dir}
                onChange={(val) => {
                  userEditedDirRef.current = true;
                  updateField('output_dir', val);
                }}
                onSelectPath={(chosenPath) => {
                  userEditedDirRef.current = true;
                  updateField('output_dir', chosenPath);
                  fetchAllData({ silent: true, dirOverride: chosenPath });
                }}
                onBlurValid={(normalized) => {
                  fetchAllData({ silent: true, dirOverride: normalized });
                }}
                authHeader={authHeader}
                hostInfo={hostInfo}
                presets={hostPresets}
                placeholder={defaultHostBackupDir}
                allowCreateFolder
                modalTitle="Select Backup Folder"
                accent="sky"
                showToast={showToast}
              />

              <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-start">
                <TextInput
                  id="backup-filename-prefix"
                  label="Filename Prefix"
                  hint="Files are named <prefix>-YYYYMMDD-HHMMSS.sql.gz (or .sql)."
                  value={form.filename_prefix}
                  onChange={(e) => updateField('filename_prefix', e.target.value)}
                  placeholder={form.emr_system === 'bahmni' ? 'bahmni-backup' : 'openmrs-backup'}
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
            </FormSection>

            {/* Step 3: Automatic Schedule */}
            <FormSection step="3" title="Automatic Schedule">
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-end">
                <TextInput
                  id="backup-schedule-name"
                  label="Schedule Name"
                  hint="Friendly label shown in the automatic backup schedules table."
                  value={form.name}
                  onChange={(e) => updateField('name', e.target.value)}
                  placeholder="Nightly OpenMRS 3 DB Backup"
                />
                <div className="md:min-h-[42px] flex flex-wrap items-center gap-5">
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
                    tooltip="Controls whether this automatic schedule runs on its timer. Uncheck to pause without deleting."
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
            </FormSection>

            <div className="flex flex-wrap items-center justify-end gap-2.5 pt-1">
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
            Runs automatically via IMNID Hub&apos;s background service for both OpenMRS 3 and Bahmni.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {schedules.length === 0 ? (
            <div className="py-8 text-center text-sm text-slate-500 dark:text-slate-400">
              No automatic backup schedules configured yet. Use the form above to schedule daily or weekly backups into{' '}
              <span className="font-mono">{form.output_dir || defaultHostBackupDir}</span>.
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
                        <div className="font-semibold text-slate-900 dark:text-white flex flex-wrap items-center gap-1.5">
                          <span>{s.name}</span>
                          <Badge variant={s.emr_system === 'bahmni' ? 'warning' : 'info'}>
                            {s.emr_system === 'bahmni' ? 'Bahmni' : 'OpenMRS 3'}
                          </Badge>
                          {!s.enabled && <Badge variant="neutral">Paused</Badge>}
                        </div>
                        <div className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
                          {s.target_mode === 'ssh'
                            ? s.use_vault_ssh
                              ? 'SSH: Saved Bahmni Vault'
                              : `SSH: ${s.ssh_username}@${s.ssh_host}:${s.ssh_port}`
                            : s.deployment_type === 'bare_metal'
                            ? 'Local Bare-Metal MySQL'
                            : `Local (${s.container_name || 'Auto-detect'})`}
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

      {/* Saved Backup Files Table (Download + Delete) */}
      <Card>
        <CardHeader className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
          <div>
            <CardTitle className="flex items-center gap-2">
              <FolderOpen className="w-4 h-4 text-sky-600 dark:text-sky-400" />
              Saved Backups in <span className="font-mono text-sm">{backupListing.output_dir || form.output_dir}</span>
            </CardTitle>
            <CardDescription>
              Download backup files to external storage or clean up old manual dumps. To restore a database, use Server Management → Database Restore.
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

      {/* Delete Schedule Confirm */}
      <ConfirmDialog
        isOpen={Boolean(pendingDeleteSched)}
        onClose={() => setPendingDeleteSched(null)}
        onConfirm={handleConfirmDeleteSchedule}
        title="Delete Backup Schedule"
        message={`Remove automatic backup schedule "${pendingDeleteSched?.name || ''}"? Existing backup files in ${pendingDeleteSched?.output_dir || defaultHostBackupDir} will NOT be deleted.`}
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
