import React, { useState, useEffect, useCallback, useRef } from 'react';
import {
  RotateCcw,
  Database,
  Server,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  FolderOpen,
  Wifi,
  Upload,
  CheckCircle2,
  AlertTriangle,
  FileArchive,
  FileCode2,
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
  MetricCard,
  Select,
  TextInput,
  Checkbox,
  AdvancedOptionsPanel,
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

const TARGET_MODE_OPTIONS = [
  { value: 'local', label: 'Local Server (Same Machine)' },
  { value: 'ssh', label: 'Remote Linux Server (via SSH)' },
];

const SOURCE_MODE_OPTIONS = [
  { value: 'backup_dir', label: 'Saved Backup File on This Computer / Host' },
  { value: 'uploaded', label: 'Upload .sql / .sql.gz File from Browser' },
];

const DbRestorePage = () => {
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

  const [form, setForm] = useState({
    emr_system: 'openmrs3',
    deployment_type: 'docker',
    target_mode: 'local',
    use_vault_ssh: false,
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
    backup_dir: '/home/backup',
    safety_backup_dir: '/home/backup',
  });

  const [sourceType, setSourceType] = useState('backup_dir');
  const [selectedFilename, setSelectedFilename] = useState('');
  const [uploadedFile, setUploadedFile] = useState(null);
  const [uploadingFile, setUploadingFile] = useState(false);
  const [createSafetyBackup, setCreateSafetyBackup] = useState(true);
  const [restartService, setRestartService] = useState(true);
  const [confirmText, setConfirmText] = useState('');

  const [envStatus, setEnvStatus] = useState(null);
  const [bahmniVault, setBahmniVault] = useState({ configured: false, host: '', port: 22, username: '' });
  const [backupListing, setBackupListing] = useState({ files: [], count: 0, total_size_human: '0 B', directory: null });
  const [loading, setLoading] = useState(true);
  const [testingConn, setTestingConn] = useState(false);
  const [connTestResult, setConnTestResult] = useState(null);
  const [runningRestore, setRunningRestore] = useState(false);
  const [showAdvancedDb, setShowAdvancedDb] = useState(false);
  const [useCustomDbCreds, setUseCustomDbCreds] = useState(false);

  const uploadInputRef = useRef(null);
  const liveJobRef = useRef(null);
  const checkedActiveJobRef = useRef(false);
  const userEditedDirRef = useRef(false);
  const authHeaderRef = useRef(authHeader);
  authHeaderRef.current = authHeader;
  const dirRef = useRef(form.backup_dir);
  dirRef.current = form.backup_dir;
  const emrRef = useRef(form.emr_system);
  emrRef.current = form.emr_system;

  const fetchWorkspace = useCallback(
    async ({ silent = false, dirOverride = null, emrOverride = null } = {}) => {
      if (!silent) setLoading(true);
      const rawDir = String(dirOverride ?? dirRef.current ?? '').trim();
      const targetDir = rawDir.toLowerCase().startsWith('[local') ? '' : rawDir;
      const targetEmr = emrOverride ?? emrRef.current ?? 'openmrs3';
      const hdrs = authHeaderRef.current ? authHeaderRef.current() : {};
      try {
        const dirParam = targetDir ? `output_dir=${encodeURIComponent(targetDir)}&` : '';
        const filesQuery = targetDir ? `?output_dir=${encodeURIComponent(targetDir)}` : '';
        const [statusRes, filesRes, vaultRes] = await Promise.all([
          fetch(
            `/api/server-management/openmrs/status?${dirParam}emr_system=${encodeURIComponent(targetEmr)}`,
            { headers: hdrs }
          ),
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
            dirRef.current === '/home/backup' &&
            hostDefault !== '/home/backup'
          ) {
            nextDefaultDir = hostDefault;
            dirRef.current = hostDefault;
            setForm((prev) =>
              prev.backup_dir === '/home/backup'
                ? { ...prev, backup_dir: hostDefault, safety_backup_dir: hostDefault }
                : prev
            );
          }
        }
        const activeFilesRes = nextDefaultDir
          ? await fetch(`/api/server-management/backups/files?output_dir=${encodeURIComponent(nextDefaultDir)}`, {
              headers: hdrs,
            })
          : filesRes;
        if (activeFilesRes.ok) {
          const listing = await activeFilesRes.json();
          setBackupListing(listing);
          setSelectedFilename((prev) => {
            const list = listing.files || [];
            if (prev && list.some((f) => f.filename === prev)) return prev;
            return list[0]?.filename || '';
          });
        }
        if (vaultRes.ok) {
          setBahmniVault(await vaultRes.json());
        }
      } catch (err) {
        if (!silent) showToast(err.message || 'Could not load restore workspace', 'error');
      } finally {
        if (!silent) setLoading(false);
      }
    },
    [showToast]
  );

  useEffect(() => {
    fetchWorkspace();
  }, [fetchWorkspace]);

  useEffect(() => {
    if (checkedActiveJobRef.current || activeJobId) return;
    checkedActiveJobRef.current = true;
    let cancelled = false;
    const attachActiveRestore = async () => {
      try {
        const hdrs = authHeaderRef.current ? authHeaderRef.current() : {};
        const res = await fetch('/api/jobs?limit=5&module=server_management', { headers: hdrs });
        if (!res?.ok || typeof res.json !== 'function') return;
        const data = await res.json().catch(() => ({}));
        const running = (data?.jobs || []).find(
          (j) =>
            (j.action === 'openmrs3_db_restore' || j.action === 'bahmni_db_restore') &&
            (j.status === 'running' || j.status === 'pending')
        );
        if (!cancelled && running?.id) {
          subscribeToJob(running.id);
        }
      } catch {
        // Ignore background auto-attach errors
      }
    };
    attachActiveRestore();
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
      fetchWorkspace({ silent: true });
    }
  }, [jobState?.status, fetchWorkspace]);

  const updateField = (key, value) => {
    setForm((prev) => ({ ...prev, [key]: value }));
  };

  const handleEmrSystemChange = (nextEmr) => {
    setConnTestResult(null);
    setForm((prev) => ({
      ...prev,
      emr_system: nextEmr,
      deployment_type: nextEmr === 'bahmni' ? 'auto' : 'docker',
      target_mode: nextEmr === 'bahmni' && bahmniVault?.configured ? 'ssh' : prev.target_mode,
      use_vault_ssh: nextEmr === 'bahmni' && Boolean(bahmniVault?.configured),
    }));
    fetchWorkspace({ silent: true, emrOverride: nextEmr });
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
      showToast(
        data.detail || (data.ok ? 'Target database connection verified.' : 'Connection check failed.'),
        data.ok ? 'success' : 'error'
      );
    } catch (err) {
      setConnTestResult({ ok: false, detail: err.message });
      showToast(err.message || 'Connection test failed', 'error');
    } finally {
      setTestingConn(false);
    }
  };

  const handleUploadFile = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploadingFile(true);
    try {
      const fd = new FormData();
      fd.append('file', file);
      const res = await fetch('/api/server-management/backups/upload', {
        method: 'POST',
        headers: authHeader(),
        body: fd,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(extractErrorMessage(data, `Upload failed (${res.status})`));
      }
      setUploadedFile(data);
      setSourceType('uploaded');
      showToast(`Uploaded & validated ${data.original_filename} (${data.size_human})`, 'success');
    } catch (err) {
      showToast(err.message || 'Failed to upload backup file', 'error');
    } finally {
      setUploadingFile(false);
      e.target.value = '';
    }
  };

  const handleExecuteRestore = async (e) => {
    e.preventDefault();
    if (isViewer) return;
    const chosenFile = sourceType === 'uploaded' ? uploadedFile?.filename || '' : selectedFilename;
    if (!chosenFile) {
      showToast('Select a saved backup file or upload a .sql / .sql.gz file first.', 'error');
      return;
    }
    if (confirmText.trim().toUpperCase() !== 'RESTORE') {
      showToast('Type RESTORE to confirm overwriting the target database.', 'error');
      return;
    }

    setRunningRestore(true);
    try {
      const res = await fetch('/api/server-management/backups/restore', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeader() },
        body: JSON.stringify({
          ...buildTargetPayload(),
          source_type: sourceType,
          backup_dir: backupListing.output_dir || form.backup_dir || defaultHostBackupDir,
          filename: chosenFile,
          create_safety_backup: Boolean(createSafetyBackup),
          safety_backup_dir: form.safety_backup_dir || form.backup_dir || defaultHostBackupDir,
          restart_emr_service: Boolean(restartService),
          confirm_text: confirmText.trim(),
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(extractErrorMessage(data, `Restore failed to start (${res.status})`));
      }
      setConfirmText('');
      showToast(`Started database restore from ${data.source_file}`, 'success');
      subscribeToJob(data.job_id);
      if (liveJobRef.current && typeof liveJobRef.current.scrollIntoView === 'function') {
        liveJobRef.current.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }
    } catch (err) {
      showToast(err.message || 'Failed to start database restore', 'error');
    } finally {
      setRunningRestore(false);
    }
  };

  const emrLabel = form.emr_system === 'bahmni' ? 'Bahmni' : 'OpenMRS 3';
  const dbContainer = envStatus?.db_container;
  const lastRestoreResult = jobState?.meta?.restore_result;
  const effectiveSourceFile = sourceType === 'uploaded' ? uploadedFile?.original_filename : selectedFilename;
  const canSubmitRestore =
    !isViewer &&
    !runningRestore &&
    Boolean(sourceType === 'uploaded' ? uploadedFile?.filename : selectedFilename) &&
    confirmText.trim().toUpperCase() === 'RESTORE';

  return (
    <div className="space-y-6 w-full">
      <PageHeader
        hero
        accent="amber"
        icon={<RotateCcw className="w-5 h-5" />}
        title="Database Restore"
        subtitle="Safely restore OpenMRS 3 or Bahmni databases from server snapshots or uploaded dumps with automatic pre-restore backups."
        breadcrumbs={[
          { label: 'Overview', to: '/' },
          { label: 'Server Management', to: '/server-management' },
          { label: 'Database Restore', to: '/server-management/db-restore' },
        ]}
        actions={
          <Button
            variant="secondary"
            size="sm"
            onClick={() => fetchWorkspace()}
            loading={loading}
            icon={<RefreshCw className="w-3.5 h-3.5" />}
          >
            Refresh
          </Button>
        }
      />

      {/* High-visibility Restore Safety Notice */}
      <div className="p-4 rounded-2xl bg-amber-50/80 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-800/70 flex items-start gap-3 text-xs sm:text-sm text-amber-900 dark:text-amber-200">
        <ShieldAlert className="w-5 h-5 text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />
        <div className="space-y-1">
          <p className="font-bold">Protected Database Restore Operation</p>
          <p className="text-xs leading-relaxed text-amber-800 dark:text-amber-300">
            Restoring replaces the tables in the selected EMR database. Keep{' '}
            <strong>Automatic Pre-Restore Safety Backup</strong> enabled (default) so IMNID Hub snapshots the live
            database before importing any SQL dump.
          </p>
        </div>
      </div>

      {/* KPI Summary */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <MetricCard
          title={`Target ${emrLabel} DB`}
          value={
            form.target_mode === 'ssh'
              ? 'Remote SSH'
              : envStatus?.effective_deployment === 'bare_metal' && envStatus?.bare_metal_ready
              ? 'Host MySQL'
              : dbContainer?.running
              ? 'Online'
              : 'Not Running'
          }
          subtitle={
            form.target_mode === 'ssh'
              ? form.use_vault_ssh && bahmniVault?.configured
                ? `Vault: ${bahmniVault.username}@${bahmniVault.host}`
                : form.ssh_host || 'Enter SSH server below'
              : dbContainer?.name || envStatus?.bare_metal_properties_file || 'Auto-detects on run'
          }
          icon={<Database className="w-5 h-5" />}
          accent={dbContainer?.running || envStatus?.bare_metal_ready || form.target_mode === 'ssh' ? 'emerald' : 'amber'}
        />
        <MetricCard
          title="Available Snapshots"
          value={String(backupListing.count || 0)}
          subtitle={`In ${backupListing.output_dir || form.backup_dir}`}
          icon={<FileArchive className="w-5 h-5" />}
          accent="teal"
        />
        <MetricCard
          title="Selected Dump"
          value={effectiveSourceFile ? (effectiveSourceFile.endsWith('.gz') ? '.sql.gz' : '.sql') : 'None'}
          subtitle={effectiveSourceFile || 'Pick a snapshot or upload a file'}
          icon={<RotateCcw className="w-5 h-5" />}
          accent="amber"
        />
      </div>

      {/* Live Restore Job Stream */}
      {activeJobId && (
        <div ref={liveJobRef} className="space-y-3 scroll-mt-4">
          <JobPanel
            jobId={activeJobId}
            jobState={jobState}
            liveLogs={liveLogs}
            isStreaming={isStreaming}
            onCancel={cancelActiveJob}
            onReset={resetJob}
            title={`${emrLabel} Database Restore`}
            showDownloadButtons={false}
            autoSaveOnComplete={false}
            allowResume={false}
          />
          {jobState?.status === 'completed' && lastRestoreResult?.source_file && (
            <div className="p-4 rounded-xl border border-emerald-200 dark:border-emerald-800/70 bg-emerald-50/70 dark:bg-emerald-950/30 text-xs text-emerald-900 dark:text-emerald-200 space-y-1">
              <p>
                <span className="font-bold">Restore completed:</span> Database{' '}
                <span className="font-mono">{lastRestoreResult.db_name}</span> restored from{' '}
                <span className="font-mono">{lastRestoreResult.source_file}</span> ({lastRestoreResult.tables_verified}{' '}
                tables verified in {lastRestoreResult.duration_seconds}s).
              </p>
              {lastRestoreResult.safety_backup_file && (
                <p>
                  Pre-restore safety snapshot preserved at{' '}
                  <span className="font-mono">{lastRestoreResult.safety_backup_path}</span>.
                </p>
              )}
            </div>
          )}
        </div>
      )}

      <form onSubmit={handleExecuteRestore} autoComplete="off" className="space-y-6">
        {/* Step 1: Target EMR Database */}
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Server className="w-4 h-4 text-amber-600 dark:text-amber-400" />
              1. Target EMR Server &amp; Database
            </CardTitle>
            <CardDescription>
              Select which EMR system (OpenMRS 3 or Bahmni) will receive the restored database.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className={`grid grid-cols-1 ${form.emr_system === 'bahmni' ? 'md:grid-cols-3' : 'md:grid-cols-2'} gap-4 items-start`}>
              <Select
                id="restore-emr-system"
                label="Target EMR System"
                hint="Choose OpenMRS 3 (Docker MariaDB) or Bahmni 0.93 / 2.x (CentOS bare-metal or Docker MySQL)."
                value={form.emr_system}
                onChange={(e) => handleEmrSystemChange(e.target.value)}
                options={EMR_SYSTEM_OPTIONS}
              />
              {form.emr_system === 'bahmni' && (
                <Select
                  id="restore-bahmni-deployment"
                  label="Bahmni Deployment Type"
                  hint="CentOS 7 Bahmni 0.93 runs bare-metal MySQL; newer setups use Docker."
                  value={form.deployment_type}
                  onChange={(e) => updateField('deployment_type', e.target.value)}
                  options={BAHMNI_DEPLOYMENT_OPTIONS}
                />
              )}
              <Select
                id="restore-target-mode"
                label="Server Location"
                hint="Local when IMNID Hub runs on the same Linux server as the EMR, or Remote SSH for another server."
                value={form.target_mode}
                onChange={(e) => {
                  updateField('target_mode', e.target.value);
                  setConnTestResult(null);
                }}
                options={TARGET_MODE_OPTIONS}
              />
            </div>

            {form.target_mode === 'local' ? (
              <div className="p-3.5 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-900/40 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
                <div className="flex items-start gap-2.5 text-xs">
                  <ShieldCheck className="w-4 h-4 text-emerald-600 dark:text-emerald-400 mt-0.5 shrink-0" />
                  <div className="text-slate-700 dark:text-slate-300">
                    {dbContainer?.running ? (
                      <>
                        Detected local target <strong className="font-mono">{dbContainer.name}</strong> ({dbContainer.image})
                      </>
                    ) : envStatus?.bare_metal_ready ? (
                      <>Detected local MySQL/MariaDB ({envStatus.bare_metal_properties_file || 'host mysql'})</>
                    ) : (
                      <>Local {emrLabel} database not currently detected — switch to Remote SSH if hosted elsewhere.</>
                    )}
                  </div>
                </div>
                <Button
                  type="button"
                  size="sm"
                  variant="secondary"
                  loading={testingConn}
                  onClick={handleTestConnection}
                  icon={<Wifi className="w-3.5 h-3.5" />}
                >
                  Test Target DB
                </Button>
              </div>
            ) : (
              <div className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-900/40 space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300">
                    Remote {emrLabel} SSH Server
                  </span>
                  <Button
                    type="button"
                    size="sm"
                    variant="secondary"
                    loading={testingConn}
                    onClick={handleTestConnection}
                    icon={<Wifi className="w-3.5 h-3.5" />}
                  >
                    Test SSH &amp; DB
                  </Button>
                </div>

                {form.emr_system === 'bahmni' && bahmniVault?.configured && (
                  <div className="p-3 rounded-lg bg-sky-50/70 dark:bg-sky-950/30 border border-sky-200/80 dark:border-sky-800/60">
                    <Checkbox
                      id="restore-use-vault-ssh"
                      label={`Use saved Bahmni SSH connection from Settings (${bahmniVault.username}@${bahmniVault.host}:${bahmniVault.port})`}
                      checked={Boolean(form.use_vault_ssh)}
                      onChange={(e) => updateField('use_vault_ssh', e.target.checked)}
                    />
                  </div>
                )}

                {!(form.emr_system === 'bahmni' && form.use_vault_ssh && bahmniVault?.configured) && (
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <TextInput
                      id="restore-ssh-host"
                      name="imnid_restore_ssh_host"
                      autoComplete="off"
                      label="SSH Host / IP"
                      value={form.ssh_host}
                      onChange={(e) => updateField('ssh_host', e.target.value)}
                      placeholder="172.16.75.128"
                    />
                    <TextInput
                      id="restore-ssh-port"
                      label="SSH Port"
                      type="number"
                      value={form.ssh_port}
                      onChange={(e) => updateField('ssh_port', e.target.value)}
                    />
                    <TextInput
                      id="restore-ssh-user"
                      name="imnid_restore_ssh_user"
                      autoComplete="off"
                      label="SSH Username"
                      value={form.ssh_username}
                      onChange={(e) => updateField('ssh_username', e.target.value)}
                      placeholder="root"
                    />
                    <TextInput
                      id="restore-ssh-pass"
                      name="imnid_restore_ssh_secret"
                      autoComplete="new-password"
                      label="SSH Password"
                      type="password"
                      value={form.ssh_password}
                      onChange={(e) => updateField('ssh_password', e.target.value)}
                      placeholder="Enter SSH password"
                    />
                  </div>
                )}

                <Checkbox
                  id="restore-ssh-sudo"
                  label="Use sudo on remote server"
                  checked={Boolean(form.ssh_use_sudo)}
                  onChange={(e) => updateField('ssh_use_sudo', e.target.checked)}
                />
              </div>
            )}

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
              hint="Optional overrides for Docker container name, database name, or manual MySQL/MariaDB credentials. Auto-detected by default."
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
                    id="restore-container-name"
                    name="imnid_restore_container"
                    autoComplete="off"
                    label="DB Container Name"
                    value={form.container_name}
                    onChange={(e) => updateField('container_name', e.target.value)}
                    placeholder="Auto-detect"
                  />
                  <TextInput
                    id="restore-db-name"
                    name="imnid_restore_db_name"
                    autoComplete="off"
                    label="Database Name"
                    value={form.db_name}
                    onChange={(e) => updateField('db_name', e.target.value)}
                    placeholder="openmrs"
                  />
                </div>
                <Checkbox
                  id="restore-custom-db-creds"
                  label="Override MySQL / MariaDB username & password manually"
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
                      id="restore-db-user"
                      name="imnid_restore_db_user"
                      autoComplete="off"
                      label="Database Username"
                      value={form.db_user}
                      onChange={(e) => updateField('db_user', e.target.value)}
                      placeholder="openmrs"
                    />
                    <TextInput
                      id="restore-db-password"
                      name="imnid_restore_db_secret"
                      autoComplete="new-password"
                      label="Database Password"
                      type="password"
                      value={form.db_password}
                      onChange={(e) => updateField('db_password', e.target.value)}
                      placeholder="Enter database password"
                    />
                  </div>
                )}
              </div>
            </AdvancedOptionsPanel>
          </CardContent>
        </Card>

        {/* Step 2: Select Backup Source */}
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <FolderOpen className="w-4 h-4 text-amber-600 dark:text-amber-400" />
              2. Choose Backup File to Restore
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className={`grid grid-cols-1 ${sourceType === 'backup_dir' ? 'md:grid-cols-3' : ''} gap-4 items-start`}>
              <Select
                id="restore-source-mode"
                label="Backup Source"
                hint="Pick an existing .sql or .sql.gz snapshot from this computer or upload one through the browser."
                value={sourceType}
                onChange={(e) => setSourceType(e.target.value)}
                options={SOURCE_MODE_OPTIONS}
              />

              {sourceType === 'backup_dir' && (
                <div className="md:col-span-2">
                  <HostDirectoryInput
                    id="restore-backup-dir"
                    name="imnid_restore_backup_dir"
                    label="Backup Folder"
                    tooltip={`Any folder on the computer running IMNID Hub${
                      hostInfo?.hostname ? ` (${hostInfo.hostname}, ${hostInfo.os_label})` : ''
                    } containing .sql or .sql.gz snapshots. Click Browse Local... to navigate.`}
                    value={form.backup_dir}
                    onChange={(val) => {
                      userEditedDirRef.current = true;
                      updateField('backup_dir', val);
                    }}
                    onSelectPath={(chosenPath) => {
                      userEditedDirRef.current = true;
                      updateField('backup_dir', chosenPath);
                      updateField('safety_backup_dir', chosenPath);
                      fetchWorkspace({ dirOverride: chosenPath });
                    }}
                    onBlurValid={(normalized) => {
                      updateField('safety_backup_dir', normalized);
                      fetchWorkspace({ dirOverride: normalized });
                    }}
                    authHeader={authHeader}
                    hostInfo={hostInfo}
                    presets={hostPresets}
                    placeholder={defaultHostBackupDir}
                    allowCreateFolder={false}
                    modalTitle="Select Folder Containing Backups"
                    accent="amber"
                    showToast={showToast}
                    extraActions={
                      <Button
                        type="button"
                        size="md"
                        variant="secondary"
                        onClick={() => {
                          const chk = validateHostDirectoryPath(form.backup_dir, hostInfo);
                          if (!chk.valid) {
                            showToast(chk.error, 'error');
                            return;
                          }
                          if (chk.normalized !== form.backup_dir) {
                            updateField('backup_dir', chk.normalized);
                          }
                          fetchWorkspace({ dirOverride: chk.normalized });
                        }}
                        icon={<RefreshCw className="w-4 h-4" />}
                      >
                        Load
                      </Button>
                    }
                  />
                </div>
              )}
            </div>

            {sourceType === 'backup_dir' ? (
              <div className="space-y-4">

                {(backupListing.files || []).length === 0 ? (
                  <div className="py-6 text-center text-xs text-slate-500 dark:text-slate-400 border border-dashed border-slate-200 dark:border-slate-800 rounded-xl">
                    No <span className="font-mono">.sql</span> or <span className="font-mono">.sql.gz</span> files found in <span className="font-mono">{backupListing.output_dir || form.backup_dir}</span>.
                    Browse another folder or switch Backup Source to Upload File.
                  </div>
                ) : (
                  <div className="border border-slate-200 dark:border-slate-800 rounded-xl overflow-hidden divide-y divide-slate-100 dark:divide-slate-800/70 max-h-72 overflow-y-auto">
                    {(backupListing.files || []).map((f) => {
                      const active = selectedFilename === f.filename;
                      return (
                        <button
                          key={f.filename}
                          type="button"
                          onClick={() => setSelectedFilename(f.filename)}
                          className={`w-full px-3.5 py-2.5 text-left flex items-center justify-between gap-3 transition-colors cursor-pointer ${
                            active
                              ? 'bg-amber-50/90 dark:bg-amber-950/40'
                              : 'hover:bg-slate-50/80 dark:hover:bg-slate-900/50'
                          }`}
                        >
                          <div className="flex items-center gap-2.5 min-w-0">
                            <input
                              type="radio"
                              name="restore_snapshot_choice"
                              checked={active}
                              onChange={() => setSelectedFilename(f.filename)}
                              className="h-4 w-4 text-amber-600 focus:ring-amber-500"
                            />
                            {f.file_format === 'sql.gz' ? (
                              <FileArchive className="w-4 h-4 text-sky-500 shrink-0" />
                            ) : (
                              <FileCode2 className="w-4 h-4 text-slate-400 shrink-0" />
                            )}
                            <span className="font-mono text-xs font-semibold text-slate-900 dark:text-white truncate">
                              {f.filename}
                            </span>
                          </div>
                          <div className="flex items-center gap-2.5 shrink-0 text-[11px] text-slate-500 dark:text-slate-400">
                            <Badge variant={f.file_format === 'sql.gz' ? 'info' : 'neutral'}>.{f.file_format}</Badge>
                            <span>{f.size_human}</span>
                            <span className="hidden sm:inline">{formatScheduleTimestamp(f.modified_at)}</span>
                          </div>
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>
            ) : (
              <div className="p-5 rounded-xl border border-dashed border-slate-300 dark:border-slate-700 bg-slate-50/60 dark:bg-slate-900/40 space-y-3">
                <input
                  ref={uploadInputRef}
                  type="file"
                  accept=".sql,.gz,.sql.gz"
                  className="hidden"
                  onChange={handleUploadFile}
                />
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="text-xs text-slate-600 dark:text-slate-300 space-y-0.5">
                    {uploadedFile ? (
                      <>
                        <p className="font-semibold text-emerald-700 dark:text-emerald-300">
                          Validated &amp; Ready: <span className="font-mono">{uploadedFile.original_filename}</span>
                        </p>
                        <p className="text-slate-500">{uploadedFile.detail}</p>
                      </>
                    ) : (
                      <p>Upload a valid MariaDB / MySQL `.sql` or `.sql.gz` dump file from your computer.</p>
                    )}
                  </div>
                  <Button
                    type="button"
                    size="sm"
                    variant="secondary"
                    loading={uploadingFile}
                    disabled={isViewer}
                    onClick={() => uploadInputRef.current?.click()}
                    icon={<Upload className="w-3.5 h-3.5" />}
                  >
                    {uploadedFile ? 'Choose Another File' : 'Upload Backup File'}
                  </Button>
                </div>
              </div>
            )}
          </CardContent>
        </Card>

        {/* Step 3: Safety Guardrails & Confirmation */}
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <AlertTriangle className="w-4 h-4 text-rose-600 dark:text-rose-400" />
              3. Safety Safeguards &amp; Confirm Restore
            </CardTitle>
            <CardDescription>
              Review safety options and type RESTORE below to execute the database restore.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-start">
              <div className="space-y-3 pt-1">
                <Checkbox
                  id="restore-safety-backup"
                  label="Take automatic pre-restore safety backup first (Recommended)"
                  tooltip="Creates a verified compressed snapshot (pre-restore-<emr>-...sql.gz) before modifying any database tables."
                  checked={createSafetyBackup}
                  onChange={(e) => setCreateSafetyBackup(e.target.checked)}
                />
                <Checkbox
                  id="restore-restart-service"
                  label={`Pause & restart ${emrLabel} application service during restore`}
                  tooltip="Prevents Hibernate table locks and stale caches by stopping the EMR backend while SQL imports and restarting it immediately after."
                  checked={restartService}
                  onChange={(e) => setRestartService(e.target.checked)}
                />
              </div>

              <TextInput
                id="restore-confirm-input"
                name="imnid_restore_confirm_text"
                autoComplete="off"
                label='Type "RESTORE" to unlock'
                hint={`Confirms overwriting ${emrLabel} database "${form.db_name || 'openmrs'}" with ${effectiveSourceFile || 'selected backup'}.`}
                value={confirmText}
                onChange={(e) => setConfirmText(e.target.value)}
                placeholder="RESTORE"
              />
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-slate-100 dark:border-slate-800">
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Source: <strong className="font-mono">{effectiveSourceFile || 'Not selected'}</strong> → Target:{' '}
                <strong>{emrLabel}</strong> (<span className="font-mono">{form.db_name || 'openmrs'}</span>)
              </p>
              <Button
                type="submit"
                variant="danger"
                loading={runningRestore}
                disabled={!canSubmitRestore}
                icon={<RotateCcw className="w-4 h-4" />}
              >
                Restore Database Now
              </Button>
            </div>
          </CardContent>
        </Card>
      </form>
    </div>
  );
};

export default DbRestorePage;
