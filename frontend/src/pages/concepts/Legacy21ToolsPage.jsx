import React, { useState, useEffect, useRef } from 'react';
import { Link } from 'react-router-dom';
import { Download, FileSpreadsheet, Wrench, Play, Upload, Server, XCircle, Terminal, CheckCircle2, Settings as SettingsIcon, RotateCcw, Search, Unlock } from 'lucide-react';
import {
  PageHeader,
  Card,
  CardHeader,
  CardTitle,
  CardDescription,
  CardContent,
  Button,
  TextInput,
  Select,
  OptionCard,
  AdvancedOptionsPanel,
  RunSummaryBar,
  JobPanel,
  DirectoryPicker,
  FileDropzone,
  FieldLabel,
} from '../../ui';
import { useAuth } from '../../context/AuthContext';
import { useToast } from '../../ui/ToastProvider';
import {
  getStoredDirectoryHandle,
  saveBlobToDirectory,
  saveBlobToNestedDirectory,
} from '../../utils/localFileSystem';
import { TOOLS_21 } from './schemaConstants';

/**
 * OpenMRS 2.1 Legacy Concepts Page
 * Support for CM-11 and CM-12 legacy format exporters and converters with real job execution.
 * Tools are listed at the top as an interactive selection row, with their forms displayed at the bottom.
 */
const Legacy21ToolsPage = () => {
  const { authHeader, isViewer } = useAuth();
  const { showToast } = useToast();

  const [selectedToolId, setSelectedToolId] = useState('cm11_legacy_export');
  const [activeJobId, setActiveJobId] = useState(null);
  const [jobState, setJobState] = useState(null);
  const [liveLogs, setLiveLogs] = useState([]);
  const [isStreaming, setIsStreaming] = useState(false);
  const [uploadingField, setUploadingField] = useState(null);
  const [cm13FolderSource, setCm13FolderSource] = useState('folder');
  const [cm16GeneratedSource, setCm16GeneratedSource] = useState('zip');
  const [cm17FolderSource, setCm17FolderSource] = useState('zip');
  const [sshTesting, setSshTesting] = useState(false);
  const [sshTestResult, setSshTestResult] = useState(null);
  const [localSavedSummary, setLocalSavedSummary] = useState('');
  const [savedSshConn, setSavedSshConn] = useState(null);
  const [savedBahmniConn, setSavedBahmniConn] = useState(null);
  const [showSshOverride, setShowSshOverride] = useState(false);
  const [rollingBack, setRollingBack] = useState(false);
  const [simScanning, setSimScanning] = useState(false);
  const [simScanResult, setSimScanResult] = useState(null);
  const [simSelectedKeys, setSimSelectedKeys] = useState({});
  const [simSearchQuery, setSimSearchQuery] = useState('');
  const [cm21Fetching, setCm21Fetching] = useState(false);
  const [cm21FetchResult, setCm21FetchResult] = useState(null);
  const [cm21SelectedKeys, setCm21SelectedKeys] = useState({});
  const [cm21SearchQuery, setCm21SearchQuery] = useState('');

  const eventSourceRef = useRef(null);
  const autoSavedOutputJobsRef = useRef(new Set());

  useEffect(() => {
    fetch('/api/settings/connections', { headers: authHeader() })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (Array.isArray(data)) {
          const bahmniEntry = data.find((c) => c.system === 'bahmni');
          if (bahmniEntry) setSavedBahmniConn(bahmniEntry);
          const sshEntry = data.find((c) => c.system === 'bahmni_ssh');
          if (sshEntry) {
            setSavedSshConn(sshEntry);
            const savedUrlLow = String(sshEntry.base_url || '').toLowerCase();
            const defaultPlatform =
              savedUrlLow.includes('mode=windows_docker') || savedUrlLow.includes('mode=windows') || savedUrlLow.includes('mode=win_docker')
                ? 'windows_docker'
                : savedUrlLow.includes('mode=docker') || savedUrlLow.startsWith('docker:')
                ? 'docker'
                : 'centos';
            setInputs((prev) => ({
              ...prev,
              cm11_deployment_type: defaultPlatform,
              cm13_deployment_type: defaultPlatform,
              cm16_deployment_type: defaultPlatform,
              cm17_deployment_type: defaultPlatform,
              cm21_deployment_type: defaultPlatform,
              ...(sshEntry.has_secret || sshEntry.local_windows_docker
                ? {
                    cm16_source_mode: 'ssh',
                    cm16_ssh_deploy: true,
                    cm16_live_ssh_deploy: true,
                  }
                : {}),
            }));
          }
        }
      })
      .catch(() => {});
  }, []);

  const [inputs, setInputs] = useState({
    cm11_server_type: 'bahmni',
    cm11_deployment_type: 'centos',
    cm11_export_mode: 'auto',
    cm11_base_url: '',
    cm11_output_dir: '/data/exports/legacy-concepts',
    cm11_filename: 'concepts.csv',
    cm11_page_limit: 250,
    cm11_delay_ms: 500,
    cm11_adaptive_throttle: true,
    cm11_db_container: '',
    cm11_db_name: '',
    cm12_input_file: '',
    cm12_parent_folder: 'MID',
    cm12_output_dir: '/data/exports',
    cm13_export_file: '',
    cm13_folder: '',
    cm13_mode: 'api',
    cm13_apply: false,
    cm13_server_type: 'bahmni',
    cm13_deployment_type: 'centos',
    cm13_base_url: '',
    cm13_docker_container: '',
    cm13_ssh_remote_dir: '',
    cm13_output_dir: '/data/exports/legacy-import',
    cm13_strict_set_check: false,
    cm13_add_to_obs_templates: true,
    cm13_existing_form_policy: 'keep',
    cm13_deploy_configs_ssh: true,
    cm13_check_only: false,
    cm13_delay_ms: 200,
    cm13_batch_size: 100,
    cm13_max_latency_ms: '',
    cm15_dd_file: '',
    cm15_existing_concepts_file: '',
    cm15_parent_folder: 'NCF_Added',
    cm15_output_dir: '/data/exports',
    cm16_source_mode: 'live',
    cm16_server_type: 'bahmni',
    cm16_deployment_type: 'centos',
    cm16_base_url: '',
    cm16_existing_app_file: '',
    cm16_existing_fc_file: '',
    cm16_generated_zip_file: '',
    cm16_generated_ui_file: '',
    cm16_generated_fc_file: '',
    cm16_output_dir: '/data/exports/bahmni-merged-config',
    cm16_ssh_host: '',
    cm16_ssh_port: '',
    cm16_ssh_user: '',
    cm16_ssh_password: '',
    cm16_ssh_remote_dir: '',
    cm16_docker_container: '',
    cm16_ssh_deploy: false,
    cm16_live_ssh_deploy: false,
    cm17_folder: '',
    cm17_export_file: '',
    cm17_apply: false,
    cm17_config_only: false,
    cm17_server_type: 'bahmni',
    cm17_deployment_type: 'centos',
    cm17_base_url: '',
    cm17_docker_container: '',
    cm17_ssh_remote_dir: '',
    cm17_output_dir: '/data/exports/legacy-tabular-import',
    cm17_add_to_obs_templates: true,
    cm17_auto_allow_decimal: true,
    cm17_table_widget_mode: 'interactive_html',
    cm17_dashboard_tab_placement: 'observations',
    cm17_dedicated_tab_title: '',
    cm17_enable_native_tabular_obs: true,
    cm17_publish_forms2: true,
    cm17_deploy_configs_ssh: true,
    cm17_delay_ms: 200,
    cm17_batch_size: 100,
    cm21_server_type: 'bahmni',
    cm21_deployment_type: 'centos',
    cm21_base_url: '',
    cm21_docker_container: '',
    cm21_ssh_remote_dir: '',
    cm21_output_dir: '/data/exports/legacy-unlock-readonly',
    cm21_deploy_configs_ssh: true,
  });

  const isDockerMode = (mode) => mode === 'docker' || mode === 'windows_docker';
  const platformLabel = (mode) =>
    mode === 'windows_docker' ? 'Windows Docker' : mode === 'docker' ? 'Ubuntu Docker' : 'CentOS Bare-Metal';
  const isLocalHostTarget = (hostStr) => {
    const raw = String(hostStr || '').trim().split('?')[0];
    if (!raw) return false;
    try {
      const normalized = raw.startsWith('ssh://') ? raw : `ssh://${raw.replace(/^https?:\/\//i, '')}`;
      const host = (new URL(normalized).hostname || '').toLowerCase().replace(/^\[|\]$/g, '');
      return host === 'localhost' || host === '127.0.0.1' || host === '::1';
    } catch {
      const bare = raw.replace(/^ssh:\/\//i, '').split('/')[0].split(':')[0].toLowerCase();
      return bare === 'localhost' || bare === '127.0.0.1';
    }
  };
  const sshReady = Boolean(savedSshConn?.has_secret || savedSshConn?.local_windows_docker);
  const isCm11LocalWindowsDocker =
    savedSshConn?.host_os === 'windows' &&
    inputs.cm11_deployment_type === 'windows_docker' &&
    isLocalHostTarget(savedSshConn?.base_url || '');
  const isCm16LocalWindowsDocker =
    savedSshConn?.host_os === 'windows' &&
    inputs.cm16_deployment_type === 'windows_docker' &&
    isLocalHostTarget(inputs.cm16_ssh_host?.trim() || savedSshConn?.base_url || '');
  const isCm13LocalWindowsDocker =
    savedSshConn?.host_os === 'windows' &&
    inputs.cm13_deployment_type === 'windows_docker' &&
    isLocalHostTarget(savedSshConn?.base_url || '');
  const isCm17LocalWindowsDocker =
    savedSshConn?.host_os === 'windows' &&
    inputs.cm17_deployment_type === 'windows_docker' &&
    isLocalHostTarget(savedSshConn?.base_url || '');
  const isCm21LocalWindowsDocker =
    savedSshConn?.host_os === 'windows' &&
    inputs.cm21_deployment_type === 'windows_docker' &&
    isLocalHostTarget(savedSshConn?.base_url || '');
  const savedBahmniHostLabel = (() => {
    const raw = String(savedBahmniConn?.base_url || '').trim();
    if (!raw) return 'Saved Connection';
    try {
      return new URL(raw).host || raw;
    } catch {
      return raw.replace(/^https?:\/\//i, '').split('/')[0] || 'Saved Connection';
    }
  })();

  const handleRollbackBackup = async (dep) => {
    if (!dep?.remote_backup_dir || rollingBack || isViewer) return;
    const confirmed = window.confirm(
      `Restore original hospital config files from backup "${dep.remote_backup_dir}" on ${dep.host} (${dep.remote_clinical_dir})?`
    );
    if (!confirmed) return;
    setRollingBack(true);
    try {
      const res = await fetch('/api/concepts/legacy-ssh-rollback', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeader() },
        body: JSON.stringify({
          backup_dir: dep.remote_backup_dir,
          ssh_host: dep.host || null,
          ssh_port: dep.port || null,
          ssh_remote_dir: dep.remote_clinical_dir || null,
          deployment_type: dep.deployment_type || null,
          docker_container: dep.docker_container || null,
          filenames: Array.isArray(dep.deployed_files) && dep.deployed_files.length > 0 ? dep.deployed_files : null,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail || `Rollback failed (HTTP ${res.status})`);
      }
      const restoredList = (data.restored_files || []).join(', ') || 'backup files';
      showToast(`Rolled back ${restoredList} from ${dep.remote_backup_dir}. Hard-refresh Bahmni (Ctrl+Shift+R).`, 'success');
    } catch (err) {
      showToast(`Rollback failed: ${err.message}`, 'error');
    } finally {
      setRollingBack(false);
    }
  };

  const handleInputChange = (field, value) => {
    setInputs((prev) => ({ ...prev, [field]: value }));
  };

  // SSE Job Listener with resilient polling fallback
  useEffect(() => {
    if (!activeJobId) return;

    let pollInterval = null;

    const fetchLogsFallback = async () => {
      try {
        const res = await fetch(`/api/jobs/${activeJobId}/logs`, {
          headers: authHeader(),
        });
        if (res.ok) {
          const text = await res.text();
          if (text) {
            const lines = text.split('\n').filter(Boolean);
            if (lines.length > 0) {
              setLiveLogs(lines);
            }
          }
        }
      } catch (e) {
        // ignore
      }
    };

    const fetchStatus = async () => {
      try {
        const res = await fetch(`/api/jobs/${activeJobId}`, {
          headers: authHeader(),
        });
        if (res.ok) {
          const data = await res.json();
          setJobState(data);
          if (data.errors && Array.isArray(data.errors) && data.errors.length > 0) {
            setLiveLogs((prev) => {
              const existing = new Set(prev);
              const toAdd = data.errors.filter((e) => !existing.has(e));
              return toAdd.length > 0 ? [...prev, ...toAdd] : prev;
            });
          }
          if (['completed', 'failed', 'cancelled', 'canceled'].includes(data.status)) {
            setIsStreaming(false);
            if (pollInterval) clearInterval(pollInterval);
            fetchLogsFallback();
          }
        }
      } catch (e) {
        console.error('Job poll error', e);
      }
    };

    fetchStatus();
    pollInterval = setInterval(fetchStatus, 2000);

    if (eventSourceRef.current) {
      eventSourceRef.current.close();
    }

    const token =
      localStorage.getItem('imnid_token') ||
      localStorage.getItem('access_token') ||
      localStorage.getItem('token') ||
      '';
    const es = new EventSource(
      `/api/jobs/${activeJobId}/stream${token ? `?token=${encodeURIComponent(token)}` : ''}`
    );
    eventSourceRef.current = es;
    setIsStreaming(true);

    const formatLogEntry = (raw) => {
      if (!raw) return '';
      if (typeof raw === 'string') return raw;
      const item = raw.item && typeof raw.item === 'object' ? raw.item : raw;
      if (item && typeof item === 'object' && item.text) {
        if (item.timestamp && item.level) {
          return `[${item.timestamp}] [${item.level}] ${item.text}`;
        }
        return String(item.text);
      }
      return String(raw.line || raw.text || raw.message || '');
    };

    const handlePayload = (parsed) => {
      if (!parsed) return;
      // Note: backend emits every log line twice — once as named `event: log`
      // and once as unnamed `data: {type: 'log'}`. Log lines are handled strictly
      // by the named `log` listener below to prevent duplicate log display.
      if (parsed.type === 'progress') {
        setJobState((prev) => ({ ...(prev || {}), ...(parsed.data || parsed) }));
      } else if (parsed.type === 'status' || parsed.type === 'state') {
        const stateData = parsed.data || parsed;
        if (stateData) {
          setJobState((prev) => ({ ...(prev || {}), ...stateData }));
          if (['completed', 'failed', 'cancelled', 'canceled'].includes(stateData.status)) {
            setIsStreaming(false);
            if (es) es.close();
            if (pollInterval) clearInterval(pollInterval);
            fetchStatus();
            fetchLogsFallback();
          }
        }
      }
    };

    es.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data);
        handlePayload(data);
      } catch {
        // Ignore non-JSON unnamed frames when named log listener is active
      }
    };

    es.addEventListener('log', (e) => {
      try {
        const data = JSON.parse(e.data);
        const line = formatLogEntry(data);
        if (line) setLiveLogs((prev) => [...prev, line]);
      } catch {
        if (e.data) setLiveLogs((prev) => [...prev, e.data]);
      }
    });

    es.addEventListener('progress', (e) => {
      try {
        const data = JSON.parse(e.data);
        if (data) setJobState((prev) => ({ ...(prev || {}), ...data }));
      } catch {}
    });

    es.addEventListener('status', (e) => {
      try {
        const data = JSON.parse(e.data);
        if (data) {
          setJobState((prev) => ({ ...(prev || {}), ...data }));
          if (['completed', 'failed', 'cancelled', 'canceled'].includes(data.status)) {
            setIsStreaming(false);
            if (es) es.close();
            if (pollInterval) clearInterval(pollInterval);
            fetchStatus();
            fetchLogsFallback();
          }
        }
      } catch {}
    });

    es.onerror = () => {
      // Keep polling fallback active and attempt log file fetch
      fetchLogsFallback();
    };

    return () => {
      if (es) es.close();
      if (pollInterval) clearInterval(pollInterval);
    };
  }, [activeJobId]);

  useEffect(() => {
    const onJobResumed = (ev) => {
      const { oldJobId, newJobId } = ev.detail || {};
      if (newJobId && oldJobId === activeJobId) {
        setLiveLogs([]);
        setJobState({ status: 'running', progress: 0, message: 'Resuming from checkpoint...' });
        setActiveJobId(newJobId);
      }
    };
    window.addEventListener('imnid:job-resumed', onJobResumed);
    return () => window.removeEventListener('imnid:job-resumed', onJobResumed);
  }, [activeJobId]);

  const handleFileUpload = async (file, targetField) => {
    if (!file) return;
    setUploadingField(targetField);
    const formData = new FormData();
    formData.append('file', file);

    try {
      const res = await fetch('/api/concepts/upload', {
        method: 'POST',
        headers: authHeader(),
        body: formData,
      });
      const data = await res.json();
      if (res.ok) {
        handleInputChange(targetField, data.filepath);
        showToast(`Uploaded "${file.name}"`, 'success');
      } else {
        showToast(data.detail || 'Upload failed', 'error');
      }
    } catch (err) {
      showToast('Upload error: ' + err.message, 'error');
    } finally {
      setUploadingField(null);
    }
  };

  const submitJob = async (endpoint, payload) => {
    setLiveLogs([]);
    setLocalSavedSummary('');
    setJobState({ status: 'queued', progress: 0 });

    try {
      const res = await fetch(endpoint, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...authHeader(),
        },
        body: JSON.stringify(payload),
      });

      const data = await res.json();
      if (res.ok) {
        setActiveJobId(data.job_id);
        showToast(`Job #${data.job_id} launched`, 'success');
      } else {
        showToast(data.detail || 'Failed to submit operation', 'error');
        setJobState({ status: 'failed', error: data.detail });
      }
    } catch (err) {
      showToast('Network error: ' + err.message, 'error');
      setJobState({ status: 'failed', error: err.message });
    }
  };

  const cancelJob = async () => {
    if (!activeJobId) return;
    try {
      await fetch(`/api/jobs/${activeJobId}/cancel`, {
        method: 'POST',
        headers: authHeader(),
      });
      setIsStreaming(false);
      showToast('Cancellation requested', 'info');
    } catch (err) {
      console.error('Failed to cancel job:', err);
    }
  };

  const downloadConfigFile = async (relPath, fileName) => {
    try {
      const encodedPath = String(relPath)
        .split('/')
        .map((seg) => encodeURIComponent(seg))
        .join('/');
      const res = await fetch(`/api/concepts/download/${encodedPath}`, {
        headers: authHeader(),
      });
      if (!res.ok) {
        throw new Error(`Server returned HTTP ${res.status}`);
      }
      const blob = await res.blob();
      const stored = getStoredDirectoryHandle();
      if (stored?.handle) {
        try {
          await saveBlobToDirectory(stored.handle, fileName, blob);
          showToast(`Saved ${fileName} to "${stored.name}"`, 'success');
          return;
        } catch (fsErr) {
          console.warn('Direct local save failed, falling back to browser download:', fsErr);
        }
      }
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = fileName;
      document.body.appendChild(a);
      a.click();
      setTimeout(() => {
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
      }, 100);
      showToast(`Downloaded ${fileName}`, 'success');
    } catch (err) {
      showToast(`Download failed: ${err.message}`, 'error');
    }
  };

  // Auto-save all individual reports & config files directly into the user's chosen local folder
  useEffect(() => {
    if (!activeJobId || jobState?.status !== 'completed') return;
    const outputFiles = jobState?.artifacts?.output_files;
    if (!Array.isArray(outputFiles) || outputFiles.length === 0) return;

    const activeOutDir =
      selectedToolId === 'cm13_legacy_import'
        ? inputs.cm13_output_dir
        : selectedToolId === 'cm16_legacy_config_merge'
        ? inputs.cm16_output_dir
        : selectedToolId === 'cm17_tabular_import'
        ? inputs.cm17_output_dir
        : selectedToolId === 'cm21_unlock_readonly_forms'
        ? inputs.cm21_output_dir
        : '';
    if (!String(activeOutDir || '').startsWith('[Local')) return;

    const stored = getStoredDirectoryHandle();
    if (!stored?.handle) return;
    if (autoSavedOutputJobsRef.current.has(activeJobId)) return;
    autoSavedOutputJobsRef.current.add(activeJobId);

    const saveAllToLocal = async () => {
      let savedCount = 0;
      for (const item of outputFiles) {
        try {
          const encodedPath = String(item.path)
            .split('/')
            .map((seg) => encodeURIComponent(seg))
            .join('/');
          const res = await fetch(`/api/concepts/download/${encodedPath}`, {
            headers: authHeader(),
          });
          if (!res.ok) continue;
          const blob = await res.blob();
          await saveBlobToNestedDirectory(stored.handle, item.rel, blob);
          savedCount += 1;
        } catch (err) {
          console.warn(`Failed to save ${item.rel} to local directory:`, err);
        }
      }
      if (savedCount > 0) {
        const msg = `Saved ${savedCount} report & config file(s) directly into local folder "${stored.name}"`;
        setLocalSavedSummary(msg);
        showToast(msg, 'success');
      }
    };

    saveAllToLocal();
  }, [activeJobId, jobState?.status, jobState?.artifacts?.output_files, selectedToolId, inputs.cm13_output_dir, inputs.cm16_output_dir, inputs.cm17_output_dir]);

  const handleTestSsh = async () => {
    if (!inputs.cm16_ssh_password && !sshReady && !isCm16LocalWindowsDocker) {
      showToast('Please save Bahmni Server (SSH) in Settings & Connections, or enter an override password.', 'warning');
      return;
    }
    setSshTesting(true);
    setSshTestResult(null);
    try {
      const res = await fetch('/api/concepts/legacy-ssh-test', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...authHeader(),
        },
        body: JSON.stringify({
          ssh_host: inputs.cm16_ssh_host?.trim() || null,
          ssh_port: inputs.cm16_ssh_port ? Number(inputs.cm16_ssh_port) : null,
          ssh_user: inputs.cm16_ssh_user?.trim() || null,
          ssh_password: inputs.cm16_ssh_password || null,
          ssh_remote_dir: inputs.cm16_ssh_remote_dir?.trim() || null,
          server_type: inputs.cm16_server_type || 'bahmni',
          deployment_type: inputs.cm16_deployment_type || 'centos',
          docker_container:
            isDockerMode(inputs.cm16_deployment_type)
              ? inputs.cm16_docker_container?.trim() || null
              : null,
        }),
      });
      const data = await res.json();
      if (res.ok) {
        setSshTestResult({ ok: true, ...data });
        showToast(data.message || 'SSH connection succeeded', 'success');
      } else {
        const msg = data.detail || 'SSH connection failed';
        setSshTestResult({ ok: false, message: msg });
        showToast(msg, 'error');
      }
    } catch (err) {
      setSshTestResult({ ok: false, message: err.message });
      showToast('SSH test error: ' + err.message, 'error');
    } finally {
      setSshTesting(false);
    }
  };

  const currentTool = TOOLS_21.find((t) => t.id === selectedToolId) || TOOLS_21[0];
  const isRunning =
    isStreaming ||
    ['queued', 'running', 'pending', 'in_progress'].includes(jobState?.status);

  const simFormKey = (item) => `${item.source || 'obs_templates'}|${String(item.uuid || item.existing_uuid || '').toLowerCase()}`;

  const getAllSelectedSimForms = (includeExact = true) => {
    if (!simScanResult) return [];
    const byKey = new Map();
    const exactKeySet = new Set((simScanResult.exact_matches || []).map(simFormKey));
    const pool = [
      ...(simScanResult.exact_matches || []),
      ...(simScanResult.suspected_matches || []),
      ...(simScanResult.all_existing_forms || []),
    ];
    for (const item of pool) {
      const k = simFormKey(item);
      if (!simSelectedKeys[k]) continue;
      if (!includeExact && exactKeySet.has(k)) continue;
      if (!byKey.has(k)) {
        byKey.set(k, {
          source: item.source,
          name: item.name || item.existing_name,
          uuid: item.uuid || item.existing_uuid,
          version: item.version || '',
          published: typeof item.published === 'boolean' ? item.published : null,
          imnid_form: item.imnid_form || '',
          replacement_name: item.imnid_form || '',
        });
      }
    }
    return Array.from(byKey.values());
  };

  const handleScanSimilarForms = async () => {
    setSimScanning(true);
    try {
      const res = await fetch('/api/concepts/legacy-similar-forms-scan', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeader() },
        body: JSON.stringify({
          folder: inputs.cm13_folder || null,
          export_file: inputs.cm13_export_file || null,
          server_type: inputs.cm13_server_type || 'bahmni',
          base_url: inputs.cm13_base_url?.trim() || null,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        showToast(data?.detail || 'Failed scanning existing forms on server.', 'error');
        return;
      }
      setSimScanResult(data);
      const nextSel = {};
      for (const ex of data.exact_matches || []) {
        nextSel[simFormKey(ex)] = true;
      }
      setSimSelectedKeys(nextSel);
      setSimSearchQuery('');
      const warnSuffix = data.warnings?.length ? ` (${data.warnings.length} warning(s))` : '';
      showToast(
        `Scanned server: ${data.exact_matches?.length || 0} exact match(es), ${data.suspected_matches?.length || 0} suspected similar form(s) across ${(data.all_existing_forms || []).length} active forms${warnSuffix}.`,
        data.warnings?.length ? 'warning' : 'success'
      );
    } catch (err) {
      showToast(`Failed scanning existing forms: ${err.message}`, 'error');
    } finally {
      setSimScanning(false);
    }
  };

  const handleApplyExistingFormsOnly = () => {
    const policy = inputs.cm13_existing_form_policy || 'keep';
    if (policy === 'keep') {
      showToast('Select Option A (Read-only UI) or Option B (Archive & Dashboard) first.', 'warning');
      return;
    }
    const chosen = getAllSelectedSimForms(true);
    if (!chosen.length) {
      showToast('Scan and tick at least one existing form first.', 'warning');
      return;
    }
    submitJob('/api/concepts/legacy-apply-existing-forms', {
      policy,
      selected_forms: chosen,
      server_type: inputs.cm13_server_type || 'bahmni',
      deployment_type: inputs.cm13_deployment_type || 'centos',
      base_url: inputs.cm13_base_url?.trim() || null,
      output_dir: inputs.cm13_output_dir || null,
      deploy_configs_ssh: Boolean(inputs.cm13_deploy_configs_ssh),
      docker_container:
        isDockerMode(inputs.cm13_deployment_type)
          ? inputs.cm13_docker_container?.trim() || null
          : null,
      ssh_remote_dir: inputs.cm13_ssh_remote_dir?.trim() || null,
    });
  };

  const cm21FormKey = (item) => `${String(item.name || '').trim().toLowerCase()}|${String(item.uuid || '').trim().toLowerCase()}`;

  const getSelectedCm21Forms = () => {
    if (!cm21FetchResult?.locked_forms) return [];
    return cm21FetchResult.locked_forms.filter((f) => Boolean(cm21SelectedKeys[cm21FormKey(f)]));
  };

  const handleFetchReadonlyForms = async () => {
    setCm21Fetching(true);
    try {
      const res = await fetch('/api/concepts/legacy-readonly-forms-fetch', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeader() },
        body: JSON.stringify({
          server_type: inputs.cm21_server_type || 'bahmni',
          deployment_type: inputs.cm21_deployment_type || 'centos',
          base_url: inputs.cm21_base_url?.trim() || null,
          docker_container: isDockerMode(inputs.cm21_deployment_type)
            ? inputs.cm21_docker_container?.trim() || null
            : null,
          ssh_remote_dir: inputs.cm21_ssh_remote_dir?.trim() || null,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        showToast(data?.detail || 'Failed fetching read-only forms from server.', 'error');
        return;
      }
      setCm21FetchResult(data);
      setCm21SelectedKeys({});
      setCm21SearchQuery('');
      const cnt = data.count || 0;
      const src = (data.source || 'server').toUpperCase();
      showToast(
        cnt > 0
          ? `Found ${cnt} read-only locked form(s) via ${src}. Tick the form(s) you want to unlock.`
          : `No IMNID read-only locked forms found via ${src}.`,
        data.warnings?.length ? 'warning' : cnt > 0 ? 'success' : 'info'
      );
    } catch (err) {
      showToast(`Failed fetching read-only forms: ${err.message}`, 'error');
    } finally {
      setCm21Fetching(false);
    }
  };

  const handleRun = async () => {
    if (selectedToolId === 'cm11_legacy_export') {
      if (
        inputs.cm11_export_mode === 'db' &&
        !sshReady &&
        !isCm11LocalWindowsDocker
      ) {
        showToast(
          'Fast Read-Only DB Export requires "Bahmni Server (SSH)" saved in Settings & Connections (or Local Windows Docker). Switch to Auto or Clinician-Safe REST if SSH is unavailable.',
          'warning'
        );
        return;
      }
      submitJob('/api/concepts/legacy-export', {
        server_type: inputs.cm11_server_type || 'bahmni',
        deployment_type: inputs.cm11_deployment_type || 'centos',
        export_mode: inputs.cm11_export_mode || 'auto',
        base_url: isDockerMode(inputs.cm11_deployment_type)
          ? inputs.cm11_base_url?.trim() || null
          : null,
        output_dir: inputs.cm11_output_dir || null,
        filename: inputs.cm11_filename || 'concepts.csv',
        page_limit: Number(inputs.cm11_page_limit) || 250,
        delay_ms: inputs.cm11_delay_ms === '' ? 500 : Number(inputs.cm11_delay_ms),
        adaptive_throttle: Boolean(inputs.cm11_adaptive_throttle),
        db_container:
          isDockerMode(inputs.cm11_deployment_type)
            ? inputs.cm11_db_container?.trim() || null
            : null,
        db_name: inputs.cm11_db_name?.trim() || null,
      });
    } else if (selectedToolId === 'cm12_legacy_conv') {
      if (!inputs.cm12_input_file) {
        showToast('Please select or upload a mapping spreadsheet first.', 'warning');
        return;
      }
      submitJob('/api/concepts/legacy-convert', {
        input_file: inputs.cm12_input_file,
        parent_folder: inputs.cm12_parent_folder || 'MID',
        output_dir: inputs.cm12_output_dir || null,
      });
    } else if (selectedToolId === 'cm13_legacy_import') {
      if (!inputs.cm13_folder && !inputs.cm13_check_only) {
        showToast('Please select or upload an import folder or zip archive first.', 'warning');
        return;
      }
      submitJob('/api/concepts/legacy-bulk-import', {
        export_file: inputs.cm13_export_file || null,
        folder: inputs.cm13_folder,
        mode: inputs.cm13_mode || 'api',
        apply: Boolean(inputs.cm13_apply),
        server_type: inputs.cm13_server_type || 'bahmni',
        deployment_type: inputs.cm13_deployment_type || 'centos',
        base_url: inputs.cm13_base_url?.trim() || null,
        output_dir: inputs.cm13_output_dir || null,
        strict_set_check: Boolean(inputs.cm13_strict_set_check),
        add_to_obs_templates: Boolean(inputs.cm13_add_to_obs_templates),
        existing_form_policy: inputs.cm13_existing_form_policy || 'keep',
        extra_existing_form_matches:
          (inputs.cm13_existing_form_policy || 'keep') !== 'keep' && simScanResult
            ? getAllSelectedSimForms(false)
            : [],
        deploy_configs_ssh: Boolean(inputs.cm13_deploy_configs_ssh),
        docker_container:
          isDockerMode(inputs.cm13_deployment_type)
            ? inputs.cm13_docker_container?.trim() || null
            : null,
        ssh_remote_dir: inputs.cm13_ssh_remote_dir?.trim() || null,
        check_only: Boolean(inputs.cm13_check_only),
        delay_ms: inputs.cm13_delay_ms === '' ? 200 : Number(inputs.cm13_delay_ms),
        batch_size: Number(inputs.cm13_batch_size) || 100,
        max_latency_ms:
          inputs.cm13_max_latency_ms && Number(inputs.cm13_max_latency_ms) > 0
            ? Number(inputs.cm13_max_latency_ms)
            : null,
      });
    } else if (selectedToolId === 'cm15_legacy_dd_diff_conv') {
      if (!inputs.cm15_dd_file) {
        showToast('Please upload the DD Differences (.xlsx) file first.', 'warning');
        return;
      }
      if (!inputs.cm15_existing_concepts_file) {
        showToast('Please upload the Existing Server Concepts (.csv) file first.', 'warning');
        return;
      }
      submitJob('/api/concepts/legacy-dd-diff-convert', {
        dd_file: inputs.cm15_dd_file,
        existing_concepts_file: inputs.cm15_existing_concepts_file,
        parent_folder: inputs.cm15_parent_folder || 'NCF_Added',
        output_dir: inputs.cm15_output_dir || null,
      });
    } else if (selectedToolId === 'cm16_legacy_config_merge') {
      const hasZip = cm16GeneratedSource === 'zip' && Boolean(inputs.cm16_generated_zip_file);
      const hasIndividual =
        cm16GeneratedSource === 'files' &&
        Boolean(inputs.cm16_generated_ui_file || inputs.cm16_generated_fc_file);
      if (!hasZip && !hasIndividual) {
        showToast(
          cm16GeneratedSource === 'zip'
            ? 'Please upload the CM-13 result .zip archive first.'
            : 'Please upload at least one generated config file (conceptSetUI.json or formConditions.js).',
          'warning'
        );
        return;
      }
      if (
        inputs.cm16_source_mode === 'upload' &&
        !inputs.cm16_existing_app_file &&
        !inputs.cm16_existing_fc_file
      ) {
        showToast(
          'In Upload mode, please upload the hospital\'s existing app.json and/or formConditions.js.',
          'warning'
        );
        return;
      }
      if (inputs.cm16_source_mode === 'ssh' && !inputs.cm16_ssh_password && !sshReady && !isCm16LocalWindowsDocker) {
        showToast('Please configure "Bahmni Server (SSH)" in Settings & Connections, or expand Override SSH Settings to enter a password.', 'warning');
        return;
      }
      const cm16WillSshDeploy =
        inputs.cm16_source_mode === 'ssh'
          ? Boolean(inputs.cm16_ssh_deploy)
          : inputs.cm16_source_mode === 'live'
          ? Boolean(inputs.cm16_live_ssh_deploy && (sshReady || isCm16LocalWindowsDocker))
          : false;
      submitJob('/api/concepts/legacy-config-merge', {
        source_mode: inputs.cm16_source_mode || 'live',
        server_type: inputs.cm16_server_type || 'bahmni',
        deployment_type: inputs.cm16_deployment_type || 'centos',
        base_url: inputs.cm16_source_mode === 'live' ? inputs.cm16_base_url?.trim() || null : null,
        existing_app_file: inputs.cm16_source_mode === 'upload' ? inputs.cm16_existing_app_file || null : null,
        existing_fc_file: inputs.cm16_source_mode === 'upload' ? inputs.cm16_existing_fc_file || null : null,
        generated_zip_file: cm16GeneratedSource === 'zip' ? inputs.cm16_generated_zip_file || null : null,
        generated_ui_file: cm16GeneratedSource === 'files' ? inputs.cm16_generated_ui_file || null : null,
        generated_fc_file: cm16GeneratedSource === 'files' ? inputs.cm16_generated_fc_file || null : null,
        output_dir: inputs.cm16_output_dir || null,
        ssh_host: inputs.cm16_source_mode === 'ssh' ? inputs.cm16_ssh_host?.trim() || null : null,
        ssh_port: inputs.cm16_source_mode === 'ssh' && inputs.cm16_ssh_port ? Number(inputs.cm16_ssh_port) : null,
        ssh_user: inputs.cm16_source_mode === 'ssh' ? inputs.cm16_ssh_user?.trim() || null : null,
        ssh_password: inputs.cm16_source_mode === 'ssh' ? inputs.cm16_ssh_password || null : null,
        ssh_remote_dir:
          inputs.cm16_source_mode === 'ssh' || cm16WillSshDeploy
            ? inputs.cm16_ssh_remote_dir?.trim() || null
            : null,
        docker_container:
          inputs.cm16_source_mode !== 'upload' && isDockerMode(inputs.cm16_deployment_type)
            ? inputs.cm16_docker_container?.trim() || null
            : null,
        ssh_deploy: cm16WillSshDeploy,
      });
    } else if (selectedToolId === 'cm17_tabular_import') {
      if (!inputs.cm17_folder) {
        showToast('Please upload a tabular form ZIP archive or select a package folder first.', 'warning');
        return;
      }
      submitJob('/api/concepts/legacy-tabular-import', {
        folder: inputs.cm17_folder,
        export_file: inputs.cm17_export_file || null,
        apply: Boolean(inputs.cm17_apply),
        config_only: Boolean(inputs.cm17_config_only),
        server_type: inputs.cm17_server_type || 'bahmni',
        deployment_type: inputs.cm17_deployment_type || 'centos',
        base_url: inputs.cm17_base_url?.trim() || null,
        output_dir: inputs.cm17_output_dir || null,
        add_to_obs_templates: Boolean(inputs.cm17_add_to_obs_templates),
        auto_allow_decimal: Boolean(inputs.cm17_auto_allow_decimal),
        table_widget_mode: inputs.cm17_table_widget_mode || 'interactive_html',
        dashboard_tab_placement: inputs.cm17_dashboard_tab_placement || 'observations',
        dedicated_tab_title: inputs.cm17_dedicated_tab_title?.trim() || null,
        enable_native_tabular_obs: Boolean(inputs.cm17_enable_native_tabular_obs),
        publish_forms2: Boolean(inputs.cm17_publish_forms2),
        deploy_configs_ssh: Boolean(inputs.cm17_deploy_configs_ssh),
        docker_container:
          isDockerMode(inputs.cm17_deployment_type)
            ? inputs.cm17_docker_container?.trim() || null
            : null,
        ssh_remote_dir: inputs.cm17_ssh_remote_dir?.trim() || null,
        delay_ms: Number(inputs.cm17_delay_ms) || 200,
        batch_size: Number(inputs.cm17_batch_size) || 100,
      });
    } else if (selectedToolId === 'cm21_unlock_readonly_forms') {
      const selected = getSelectedCm21Forms();
      if (!selected.length) {
        showToast('Fetch read-only forms and tick at least one form to unlock first.', 'warning');
        return;
      }
      const totalLocked = cm21FetchResult?.locked_forms?.length || 0;
      submitJob('/api/concepts/legacy-unlock-readonly-forms', {
        selected_forms: selected.map((f) => ({
          name: f.name,
          uuid: f.uuid || '',
          source: f.source || 'obs_templates',
        })),
        unlock_all: totalLocked > 0 && selected.length === totalLocked,
        server_type: inputs.cm21_server_type || 'bahmni',
        deployment_type: inputs.cm21_deployment_type || 'centos',
        base_url: inputs.cm21_base_url?.trim() || null,
        output_dir: inputs.cm21_output_dir || null,
        deploy_configs_ssh: Boolean(inputs.cm21_deploy_configs_ssh),
        docker_container: isDockerMode(inputs.cm21_deployment_type)
          ? inputs.cm21_docker_container?.trim() || null
          : null,
        ssh_remote_dir: inputs.cm21_ssh_remote_dir?.trim() || null,
      });
    }
  };

  const renderServerPathOverrides = (prefix) => {
    const depType = inputs[`${prefix}_deployment_type`];
    const baseUrl = inputs[`${prefix}_base_url`];
    const container = inputs[`${prefix}_docker_container`];
    const remoteDir = inputs[`${prefix}_ssh_remote_dir`];
    return (
      <AdvancedOptionsPanel
        title={isDockerMode(depType) ? 'Docker & Config Path Overrides' : 'Server URL & Config Path Overrides'}
        hint="Leave blank to use saved Bahmni / SSH vault defaults and auto-discovery"
        isModified={Boolean(baseUrl || container || remoteDir)}
        summaryChips={[
          { label: 'URL', value: baseUrl ? 'Custom' : 'Saved Vault', modified: Boolean(baseUrl) },
          ...(isDockerMode(depType)
            ? [{ label: 'Container', value: container || 'Auto', modified: Boolean(container) }]
            : []),
          { label: 'Config Path', value: remoteDir ? 'Custom' : 'Auto', modified: Boolean(remoteDir) },
        ]}
        onReset={() =>
          setInputs((prev) => ({
            ...prev,
            [`${prefix}_base_url`]: '',
            [`${prefix}_docker_container`]: '',
            [`${prefix}_ssh_remote_dir`]: '',
          }))
        }
      >
        <div className={`grid grid-cols-1 ${isDockerMode(depType) ? 'md:grid-cols-3' : 'md:grid-cols-2'} gap-3`}>
          <TextInput
            label="Server URL"
            tooltip={`Optional ${platformLabel(depType)} Bahmni server URL to override the saved connection.`}
            value={baseUrl}
            onChange={(e) => handleInputChange(`${prefix}_base_url`, e.target.value)}
            placeholder="Blank = saved Bahmni URL"
          />
          {isDockerMode(depType) && (
            <TextInput
              label="Container Name"
              tooltip="Optional Docker container name if your Bahmni server uses a custom container."
              value={container}
              onChange={(e) => handleInputChange(`${prefix}_docker_container`, e.target.value)}
              placeholder="Blank = Auto-Discover container"
            />
          )}
          <TextInput
            label="Config Path"
            tooltip="Optional folder path on the Bahmni server where clinical configuration files live."
            value={remoteDir}
            onChange={(e) => handleInputChange(`${prefix}_ssh_remote_dir`, e.target.value)}
            placeholder={
              depType === 'windows_docker'
                ? 'Blank = Auto-Discover (or C:\\bahmni-config\\openmrs\\apps\\clinical)'
                : depType === 'docker'
                ? 'Blank = Auto-Discover mount/volume'
                : 'Blank = /var/www/bahmni_config/openmrs/apps/clinical'
            }
          />
        </div>
      </AdvancedOptionsPanel>
    );
  };

  return (
    <div className="space-y-6 w-full">
      <PageHeader
        hero
        accent="amber"
        icon={<Wrench className="w-5 h-5" />}
        title="Legacy 2.1 Tools"
        subtitle="Export, convert, bulk import, merge Bahmni configs, and deploy tabular forms for OpenMRS 2.1 / Bahmni 0.93."
        breadcrumbs={[
          { label: 'Overview', to: '/' },
          { label: 'Concepts & Forms', to: '/concepts' },
          { label: 'Legacy 2.1 Tools' },
        ]}
      />

      {/* Top Tool Selector — spacious 3-column grid so full CM tool names never truncate */}
      <div className="bg-white dark:bg-[#0e1525] rounded-2xl border border-slate-200/80 dark:border-slate-800/90 p-4 sm:p-5 shadow-card">
        <div className="flex items-center justify-between gap-2 mb-3.5">
          <span className="text-xs font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">
            Select Legacy 2.1 Utility ({TOOLS_21.length} Tools)
          </span>
          <span className="text-xs font-semibold text-amber-700 dark:text-amber-300 bg-amber-50 dark:bg-amber-950/50 border border-amber-200/80 dark:border-amber-800/60 px-2.5 py-0.5 rounded-full">
            Active: {currentTool.code}
          </span>
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
          {TOOLS_21.map((tool) => {
            const isSelected = selectedToolId === tool.id;
            const ToolIcon = tool.icon || Wrench;
            return (
              <button
                key={tool.id}
                type="button"
                aria-pressed={isSelected}
                title={tool.desc || tool.name}
                onClick={() => setSelectedToolId(tool.id)}
                className={`group relative p-3.5 rounded-xl text-left transition-all duration-150 border flex flex-col gap-2 cursor-pointer ${
                  isSelected
                    ? 'bg-gradient-to-br from-teal-50/90 to-cyan-50/50 dark:from-teal-950/60 dark:to-cyan-950/30 border-teal-500 dark:border-teal-400 text-teal-950 dark:text-teal-50 shadow-card ring-2 ring-teal-500/20'
                    : 'border-slate-200/85 dark:border-slate-800 hover:border-teal-300 dark:hover:border-teal-700/80 bg-slate-50/50 dark:bg-slate-900/50 text-slate-800 dark:text-slate-200 hover:bg-white dark:hover:bg-slate-900 hover:shadow-sm hover:-translate-y-0.5'
                }`}
              >
                <div className="flex items-center justify-between gap-2 w-full">
                  <div className="flex items-center gap-2">
                    <div
                      className={`w-8 h-8 rounded-lg flex items-center justify-center border shrink-0 transition-colors ${
                        isSelected
                          ? 'bg-gradient-to-b from-teal-500 to-teal-600 text-white border-teal-600 shadow-xs'
                          : 'bg-white dark:bg-slate-800 text-slate-600 dark:text-slate-300 border-slate-200/90 dark:border-slate-700 group-hover:text-teal-600 dark:group-hover:text-teal-400'
                      }`}
                    >
                      <ToolIcon className="w-4 h-4" />
                    </div>
                    <span
                      className={`font-mono text-xs font-bold tracking-wide px-2 py-0.5 rounded-md border ${
                        isSelected
                          ? 'bg-teal-600 text-white border-teal-600 dark:bg-teal-500 dark:border-teal-400'
                          : 'bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-300 border-slate-200/80 dark:border-slate-700'
                      }`}
                    >
                      {tool.code}
                    </span>
                  </div>
                  {isSelected && (
                    <span className="w-2 h-2 rounded-full bg-teal-500 dark:bg-teal-400 shadow-[0_0_6px_rgba(20,184,166,0.7)] shrink-0" />
                  )}
                </div>
                <div className="font-bold text-sm leading-snug text-slate-900 dark:text-white">
                  {tool.name}
                </div>
              </button>
            );
          })}
        </div>
      </div>

      {/* Selected Tool Form & Run Card */}
      <div className="space-y-6">
        <Card>
          <CardHeader>
            <div className="flex items-center gap-2">
              <span className="font-sans text-xs font-bold text-teal-700 dark:text-teal-300 px-2 py-0.5 rounded bg-teal-50 dark:bg-teal-950/60 border border-teal-200 dark:border-teal-800">
                {currentTool.code}
              </span>
              <CardTitle>{currentTool.name}</CardTitle>
            </div>
          </CardHeader>
          <CardContent className="space-y-4">
            {/* CM-11 */}
            {selectedToolId === 'cm11_legacy_export' && (
              <div className="space-y-5">
                <div className="flex flex-col gap-3 p-3.5 rounded-xl bg-slate-50/90 dark:bg-slate-850/80 border border-slate-200 dark:border-slate-800 border-l-[3px] border-l-teal-500 text-sm text-slate-800 dark:text-slate-200">
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                    <div className="flex items-center gap-2.5">
                      <Server className="w-5 h-5 text-teal-600 dark:text-teal-400 shrink-0" />
                      <span>
                        Target:{' '}
                        <strong>
                          {inputs.cm11_server_type === 'bahmni'
                            ? isDockerMode(inputs.cm11_deployment_type)
                              ? `Bahmni / OpenMRS 2.x (${platformLabel(inputs.cm11_deployment_type)})`
                              : 'Bahmni 0.93 / OpenMRS 2.x (CentOS Bare-Metal)'
                            : 'OpenMRS 3.x (Localhost)'}
                        </strong>
                      </span>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-slate-500 dark:text-slate-400 text-xs font-semibold">Platform:</span>
                      <div className="flex flex-wrap rounded-lg bg-white dark:bg-slate-900 p-0.5 border border-slate-300 dark:border-slate-700">
                        <button
                          type="button"
                          onClick={() => handleInputChange('cm11_deployment_type', 'centos')}
                          className={`px-2.5 py-1 text-xs font-semibold rounded-md transition-colors cursor-pointer ${
                            inputs.cm11_deployment_type === 'centos'
                              ? 'bg-teal-600 text-white shadow-2xs'
                              : 'text-slate-600 dark:text-slate-400 hover:text-slate-900'
                          }`}
                        >
                          CentOS (Bare-Metal)
                        </button>
                        <button
                          type="button"
                          onClick={() => handleInputChange('cm11_deployment_type', 'docker')}
                          className={`px-2.5 py-1 text-xs font-semibold rounded-md transition-colors cursor-pointer ${
                            inputs.cm11_deployment_type === 'docker'
                              ? 'bg-teal-600 text-white shadow-2xs'
                              : 'text-slate-600 dark:text-slate-400 hover:text-slate-900'
                          }`}
                        >
                          Ubuntu (Docker)
                        </button>
                        <button
                          type="button"
                          onClick={() => handleInputChange('cm11_deployment_type', 'windows_docker')}
                          className={`px-2.5 py-1 text-xs font-semibold rounded-md transition-colors cursor-pointer ${
                            inputs.cm11_deployment_type === 'windows_docker'
                              ? 'bg-teal-600 text-white shadow-2xs'
                              : 'text-slate-600 dark:text-slate-400 hover:text-slate-900'
                          }`}
                        >
                          Windows (Docker)
                        </button>
                      </div>
                      <span className="text-slate-500 dark:text-slate-400 text-xs font-semibold ml-1">Connection:</span>
                      <select
                        value={inputs.cm11_server_type}
                        onChange={(e) => handleInputChange('cm11_server_type', e.target.value)}
                        className="bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 text-slate-800 dark:text-slate-200 rounded-lg px-3 py-1.5 text-xs font-semibold focus:outline-none focus:ring-2 focus:ring-teal-500"
                      >
                        <option value="bahmni">
                          {isDockerMode(inputs.cm11_deployment_type)
                            ? `Bahmni (Saved Connection — ${platformLabel(inputs.cm11_deployment_type)})`
                            : `Bahmni 0.93 (CentOS: ${savedBahmniHostLabel})`}
                        </option>
                        <option value="openmrs">OpenMRS 3.x (Localhost)</option>
                      </select>
                    </div>
                  </div>
                  {isDockerMode(inputs.cm11_deployment_type) && (
                    <div className="pt-2 border-t border-slate-200/80 dark:border-slate-800">
                      <TextInput
                        label="Server URL"
                        tooltip={`Optional ${platformLabel(inputs.cm11_deployment_type)} Bahmni URL to override the saved connection.`}
                        value={inputs.cm11_base_url}
                        onChange={(e) => handleInputChange('cm11_base_url', e.target.value)}
                        placeholder="Leave blank to use saved Bahmni connection, or enter e.g. https://10.0.0.10/openmrs or http://10.0.0.10:8080/openmrs"
                      />
                    </div>
                  )}
                </div>

                {/* Export Strategy & Live-EMR Protection */}
                <div className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-900/40 space-y-3">
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                    <div>
                      <label className="block text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300">
                        Export Engine &amp; Live-EMR Protection
                      </label>
                      <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
                        Prevents OpenMRS 2.1 JVM heap spikes and EMR slowdowns on hospitals with 60,000+ concepts.
                      </p>
                    </div>
                    <span
                      className={`inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-semibold border shrink-0 ${
                        inputs.cm11_export_mode === 'rest'
                          ? 'bg-sky-50 dark:bg-sky-950/50 text-sky-700 dark:text-sky-300 border-sky-200 dark:border-sky-800'
                          : sshReady || isCm11LocalWindowsDocker
                          ? 'bg-emerald-50 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-300 border-emerald-200 dark:border-emerald-800'
                          : 'bg-amber-50 dark:bg-amber-950/50 text-amber-700 dark:text-amber-300 border-amber-200 dark:border-amber-800'
                      }`}
                    >
                      {inputs.cm11_export_mode === 'rest'
                        ? 'Throttled REST Mode'
                        : sshReady || isCm11LocalWindowsDocker
                        ? 'Zero-Impact DB Ready (2–4s)'
                        : 'SSH Not Saved — REST Fallback'}
                    </span>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                    {[
                      {
                        id: 'auto',
                        title: 'Auto (Recommended)',
                        desc: 'Fast Read-Only DB first; safe REST fallback',
                      },
                      {
                        id: 'db',
                        title: 'Fast Read-Only DB',
                        desc: 'Direct MySQL (0% OpenMRS JVM load, 2–4s)',
                      },
                      {
                        id: 'rest',
                        title: 'Clinician-Safe REST',
                        desc: 'Single session + adaptive latency pacing',
                      },
                    ].map((opt) => {
                      const active = inputs.cm11_export_mode === opt.id;
                      return (
                        <button
                          key={opt.id}
                          type="button"
                          onClick={() => handleInputChange('cm11_export_mode', opt.id)}
                          className={`text-left p-2.5 rounded-lg border transition-all cursor-pointer ${
                            active
                              ? 'bg-teal-600 text-white border-teal-600 shadow-xs'
                              : 'bg-white dark:bg-slate-850 text-slate-700 dark:text-slate-300 border-slate-200 dark:border-slate-700 hover:border-teal-400/70 dark:hover:border-teal-700'
                          }`}
                        >
                          <div className="text-xs font-bold">{opt.title}</div>
                          <div className={`text-[11px] mt-0.5 ${active ? 'text-teal-50' : 'text-slate-500 dark:text-slate-400'}`}>
                            {opt.desc}
                          </div>
                        </button>
                      );
                    })}
                  </div>

                  {inputs.cm11_export_mode !== 'rest' && !sshReady && !isCm11LocalWindowsDocker && (
                    <div className="p-2.5 rounded-lg bg-amber-50/45 dark:bg-amber-950/25 border border-amber-200/90 dark:border-amber-800/70 border-l-[3px] border-l-amber-500 text-[11px] text-amber-900 dark:text-amber-200">
                      <strong>Tip for 60,000+ concept servers:</strong> Save{' '}
                      <Link to="/settings" className="underline font-bold">
                        Bahmni Server (SSH) in Settings &amp; Connections
                      </Link>{' '}
                      to enable 2–4 second Zero-Impact Read-Only MySQL export (zero Tomcat/OpenMRS load). Without SSH, Auto mode safely uses throttled REST.
                    </div>
                  )}

                  <AdvancedOptionsPanel
                    title="Database & REST Throttling"
                    hint="Optional DB/container overrides and REST request pacing"
                    isModified={Boolean(
                      inputs.cm11_db_container ||
                      inputs.cm11_db_name ||
                      Number(inputs.cm11_page_limit) !== 250 ||
                      Number(inputs.cm11_delay_ms) !== 500 ||
                      !inputs.cm11_adaptive_throttle
                    )}
                    summaryChips={[
                      ...(inputs.cm11_db_container ? [{ label: 'Container', value: inputs.cm11_db_container, modified: true }] : []),
                      ...(inputs.cm11_db_name ? [{ label: 'DB', value: inputs.cm11_db_name, modified: true }] : []),
                      { label: 'Batch', value: inputs.cm11_page_limit, modified: Number(inputs.cm11_page_limit) !== 250 },
                      { label: 'Delay', value: `${inputs.cm11_delay_ms}ms`, modified: Number(inputs.cm11_delay_ms) !== 500 },
                      { label: 'Adaptive', value: inputs.cm11_adaptive_throttle ? 'ON' : 'OFF', modified: !inputs.cm11_adaptive_throttle },
                    ]}
                    presets={[
                      {
                        label: 'Standard (250 / 500ms)',
                        active: Number(inputs.cm11_page_limit) === 250 && Number(inputs.cm11_delay_ms) === 500 && Boolean(inputs.cm11_adaptive_throttle),
                        onClick: () => setInputs((prev) => ({ ...prev, cm11_page_limit: 250, cm11_delay_ms: 500, cm11_adaptive_throttle: true })),
                      },
                      {
                        label: 'Gentle Server (100 / 1000ms)',
                        active: Number(inputs.cm11_page_limit) === 100 && Number(inputs.cm11_delay_ms) === 1000,
                        onClick: () => setInputs((prev) => ({ ...prev, cm11_page_limit: 100, cm11_delay_ms: 1000, cm11_adaptive_throttle: true })),
                      },
                    ]}
                    onReset={() => setInputs((prev) => ({
                      ...prev,
                      cm11_db_container: '',
                      cm11_db_name: '',
                      cm11_page_limit: 250,
                      cm11_delay_ms: 500,
                      cm11_adaptive_throttle: true,
                    }))}
                  >
                    <div className="space-y-3">
                      {inputs.cm11_export_mode !== 'rest' && (
                        <div className={`grid grid-cols-1 ${isDockerMode(inputs.cm11_deployment_type) ? 'md:grid-cols-2' : ''} gap-3`}>
                          {isDockerMode(inputs.cm11_deployment_type) && (
                            <TextInput
                              label="MySQL Container"
                              tooltip="Optional Docker container name for the Bahmni MySQL database if using a custom container."
                              value={inputs.cm11_db_container}
                              onChange={(e) => handleInputChange('cm11_db_container', e.target.value)}
                              placeholder="Blank = Auto-Discover (e.g. openmrsdb)"
                            />
                          )}
                          <TextInput
                            label="Database Name"
                            tooltip="Optional OpenMRS database schema name inside MySQL (defaults to openmrs)."
                            value={inputs.cm11_db_name}
                            onChange={(e) => handleInputChange('cm11_db_name', e.target.value)}
                            placeholder="Blank = Auto-Detect (default: openmrs)"
                          />
                        </div>
                      )}
                      {inputs.cm11_export_mode !== 'db' && (
                        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 items-end">
                          <TextInput
                            label="Batch Size"
                            tooltip="Number of concepts requested per REST API page (50 to 500)."
                            type="number"
                            value={String(inputs.cm11_page_limit)}
                            onChange={(e) => handleInputChange('cm11_page_limit', e.target.value)}
                            placeholder="250"
                          />
                          <TextInput
                            label="Batch Delay (ms)"
                            tooltip="Wait time in milliseconds between REST requests to avoid overloading the server."
                            type="number"
                            value={String(inputs.cm11_delay_ms)}
                            onChange={(e) => handleInputChange('cm11_delay_ms', e.target.value)}
                            placeholder="500"
                          />
                          <OptionCard
                            id="cm11-adaptive-throttle"
                            title="Adaptive Throttling"
                            tooltip="Auto-slows REST pages if server latency spikes."
                            checked={Boolean(inputs.cm11_adaptive_throttle)}
                            onChange={(e) => handleInputChange('cm11_adaptive_throttle', e.target.checked)}
                          />
                        </div>
                      )}
                    </div>
                  </AdvancedOptionsPanel>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-start">
                  <DirectoryPicker
                    label="Output Directory"
                    tooltip="Folder where the exported server concepts CSV file will be saved."
                    value={inputs.cm11_output_dir}
                    onChange={(val) => handleInputChange('cm11_output_dir', val)}
                  />
                  <TextInput
                    label="Output Filename"
                    tooltip="Name of the CSV file created inside the output folder (for example, concepts.csv)."
                    value={inputs.cm11_filename}
                    onChange={(e) => handleInputChange('cm11_filename', e.target.value)}
                    placeholder="concepts.csv"
                  />
                </div>
              </div>
            )}

            {/* CM-12 */}
            {selectedToolId === 'cm12_legacy_conv' && (
              <div className="space-y-5">
                <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 items-start">
                  <FileDropzone
                    label="Mapping File"
                    tooltip="Excel or CSV spreadsheet mapping DHIS2 data elements to OpenMRS concepts (.xlsx, .xls, .csv)."
                    accept=".xlsx,.xls,.csv"
                    filePath={inputs.cm12_input_file}
                    uploading={uploadingField === 'cm12_input_file'}
                    onFileSelect={(file) => handleFileUpload(file, 'cm12_input_file')}
                    onRemove={() => handleInputChange('cm12_input_file', '')}
                  />

                  <div className="space-y-3">
                    <DirectoryPicker
                      label="Output Directory"
                      tooltip="Parent folder where the generated program and concept set files will be saved."
                      value={inputs.cm12_output_dir}
                      onChange={(val) => handleInputChange('cm12_output_dir', val)}
                    />
                    <TextInput
                      label="Output Folder Name"
                      tooltip="Top-level subfolder name created to group generated concept files (for example, MID)."
                      value={inputs.cm12_parent_folder}
                      onChange={(e) => handleInputChange('cm12_parent_folder', e.target.value)}
                      placeholder="MID"
                    />
                  </div>
                </div>
              </div>
            )}

            {/* CM-13 */}
            {selectedToolId === 'cm13_legacy_import' && (
              <div className="space-y-5">
                {/* Execution Mode & Safety Controls */}
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <div className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-900/40 space-y-2">
                    <label className="block text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300">
                      Import Delivery Mode
                    </label>
                    <div className="flex gap-2">
                      <button
                        type="button"
                        onClick={() => handleInputChange('cm13_mode', 'api')}
                        className={`flex-1 py-2 px-3 rounded-lg text-xs font-semibold border transition-all cursor-pointer ${
                          inputs.cm13_mode === 'api'
                            ? 'bg-teal-600 text-white border-teal-600 shadow-xs'
                            : 'bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-300 border-slate-300 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-700'
                        }`}
                      >
                        REST API Mode (Direct)
                      </button>
                      <button
                        type="button"
                        onClick={() => handleInputChange('cm13_mode', 'csv')}
                        className={`flex-1 py-2 px-3 rounded-lg text-xs font-semibold border transition-all cursor-pointer ${
                          inputs.cm13_mode === 'csv'
                            ? 'bg-teal-600 text-white border-teal-600 shadow-xs'
                            : 'bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-300 border-slate-300 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-700'
                        }`}
                      >
                        Bahmni Admin CSV Mode
                      </button>
                    </div>
                    <p className="text-[11px] text-slate-500 dark:text-slate-400">
                      {inputs.cm13_mode === 'api'
                        ? 'Creates concepts directly via REST API with polite pacing, adaptive back-off, and state persistence.'
                        : 'Generates chunked CSV upload files and upload_order.txt for Bahmni Admin CSV management.'}
                    </p>
                  </div>

                  <div className={`p-4 rounded-xl border border-l-[3px] transition-all ${
                    inputs.cm13_apply
                      ? 'border-amber-200/90 dark:border-amber-800/70 border-l-amber-500 bg-amber-50/40 dark:bg-amber-950/25'
                      : 'border-slate-200 dark:border-slate-800 border-l-teal-500 bg-slate-50/80 dark:bg-slate-900/50'
                  }`}>
                    <label className="block text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300 mb-2">
                      Execution Safety Control
                    </label>
                    <div className="flex items-center justify-between">
                      <div>
                        <span className={`text-xs font-bold ${inputs.cm13_apply ? 'text-amber-800 dark:text-amber-300' : 'text-teal-800 dark:text-teal-300'}`}>
                          {inputs.cm13_apply ? '⚠️ Live Apply Mode (Modifications Enabled)' : '🛡️ Safe Dry-Run Plan Only'}
                        </span>
                        <p className="text-[11px] text-slate-600 dark:text-slate-400 mt-0.5">
                          {inputs.cm13_apply
                            ? 'Will create concepts on the server or write chunked files.'
                            : 'Analyzes files & produces plan reports without touching existing data.'}
                        </p>
                      </div>
                      <label className="relative inline-flex items-center cursor-pointer">
                        <input
                          type="checkbox"
                          className="sr-only peer"
                          checked={inputs.cm13_apply}
                          onChange={(e) => handleInputChange('cm13_apply', e.target.checked)}
                        />
                        <div className="w-11 h-6 bg-slate-300 peer-focus:outline-none rounded-full peer dark:bg-slate-700 peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-slate-300 after:border after:rounded-full after:h-5 after:w-5 after:transition-all dark:border-slate-600 peer-checked:bg-amber-600"></div>
                      </label>
                    </div>
                  </div>
                </div>

                {/* Server selection for API mode */}
                {inputs.cm13_mode === 'api' && (
                  <div className="flex flex-col gap-3 p-3.5 rounded-xl bg-slate-50/90 dark:bg-slate-850/80 border border-slate-200 dark:border-slate-800 border-l-[3px] border-l-teal-500 text-sm text-slate-800 dark:text-slate-200">
                    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                      <div className="flex items-center gap-2.5">
                        <Server className="w-5 h-5 text-teal-600 dark:text-teal-400 shrink-0" />
                        <span>
                          Target Server:{' '}
                          <strong>
                            {inputs.cm13_server_type === 'bahmni'
                              ? isDockerMode(inputs.cm13_deployment_type)
                                ? `Bahmni / OpenMRS 2.x (${platformLabel(inputs.cm13_deployment_type)})`
                                : `Bahmni 0.93 / OpenMRS 2.x (CentOS: ${savedBahmniHostLabel})`
                              : 'OpenMRS 3.x (Localhost)'}
                          </strong>
                        </span>
                      </div>
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-slate-500 dark:text-slate-400 text-xs font-semibold">Platform:</span>
                        <div className="flex flex-wrap rounded-lg bg-white dark:bg-slate-900 p-0.5 border border-slate-300 dark:border-slate-700">
                          <button
                            type="button"
                            onClick={() => handleInputChange('cm13_deployment_type', 'centos')}
                            className={`px-2.5 py-1 text-xs font-semibold rounded-md transition-colors cursor-pointer ${
                              inputs.cm13_deployment_type === 'centos'
                                ? 'bg-teal-600 text-white shadow-2xs'
                                : 'text-slate-600 dark:text-slate-400 hover:text-slate-900'
                            }`}
                          >
                            CentOS (Bare-Metal)
                          </button>
                          <button
                            type="button"
                            onClick={() => handleInputChange('cm13_deployment_type', 'docker')}
                            className={`px-2.5 py-1 text-xs font-semibold rounded-md transition-colors cursor-pointer ${
                              inputs.cm13_deployment_type === 'docker'
                                ? 'bg-teal-600 text-white shadow-2xs'
                                : 'text-slate-600 dark:text-slate-400 hover:text-slate-900'
                            }`}
                          >
                            Ubuntu (Docker)
                          </button>
                          <button
                            type="button"
                            onClick={() => handleInputChange('cm13_deployment_type', 'windows_docker')}
                            className={`px-2.5 py-1 text-xs font-semibold rounded-md transition-colors cursor-pointer ${
                              inputs.cm13_deployment_type === 'windows_docker'
                                ? 'bg-teal-600 text-white shadow-2xs'
                                : 'text-slate-600 dark:text-slate-400 hover:text-slate-900'
                            }`}
                          >
                            Windows (Docker)
                          </button>
                        </div>
                        <span className="text-slate-500 dark:text-slate-400 text-xs font-semibold ml-1">Connection:</span>
                        <select
                          value={inputs.cm13_server_type}
                          onChange={(e) => handleInputChange('cm13_server_type', e.target.value)}
                          className="bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 text-slate-800 dark:text-slate-200 rounded-lg px-3 py-1.5 text-xs font-semibold focus:outline-none focus:ring-2 focus:ring-teal-500"
                        >
                          <option value="bahmni">
                            {isDockerMode(inputs.cm13_deployment_type)
                              ? `Bahmni (Saved Connection — ${platformLabel(inputs.cm13_deployment_type)})`
                              : `Bahmni 0.93 (CentOS: ${savedBahmniHostLabel})`}
                          </option>
                          <option value="openmrs">OpenMRS 3.x (Localhost)</option>
                        </select>
                      </div>
                    </div>

                    {renderServerPathOverrides('cm13')}
                  </div>
                )}

                {/* File / Folder Inputs & Output Directory */}
                <div className="grid grid-cols-1 lg:grid-cols-3 gap-4 items-start">
                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between min-h-[28px]">
                      <FieldLabel
                        label="Concepts Snapshot"
                        tooltip="Optional CM-11 CSV export of existing server concepts to prevent duplicate creation. If left blank, the most recent export is used."
                      />
                    </div>
                    <FileDropzone
                      accept=".csv"
                      filePath={inputs.cm13_export_file}
                      uploading={uploadingField === 'cm13_export_file'}
                      onFileSelect={(file) => handleFileUpload(file, 'cm13_export_file')}
                      onRemove={() => handleInputChange('cm13_export_file', '')}
                    />
                  </div>

                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between min-h-[28px]">
                      <FieldLabel
                        label="Import Source"
                        tooltip="Select a folder containing concepts.csv and concept_sets.csv (recursively scanned), or upload a .zip package exported from CM-12."
                      />
                      <div className="flex rounded-md bg-slate-100 dark:bg-slate-800 p-0.5 border border-slate-200 dark:border-slate-700">
                        <button
                          type="button"
                          onClick={() => {
                            setCm13FolderSource('folder');
                            if (inputs.cm13_folder?.endsWith('.zip')) {
                              handleInputChange('cm13_folder', '');
                            }
                          }}
                          className={`px-2 py-0.5 text-[11px] font-semibold rounded transition-colors cursor-pointer ${
                            cm13FolderSource === 'folder'
                              ? 'bg-white dark:bg-slate-900 text-teal-700 dark:text-teal-300 shadow-2xs'
                              : 'text-slate-600 dark:text-slate-400 hover:text-slate-900'
                          }`}
                        >
                          Folder Tree
                        </button>
                        <button
                          type="button"
                          onClick={() => setCm13FolderSource('zip')}
                          className={`px-2 py-0.5 text-[11px] font-semibold rounded transition-colors cursor-pointer ${
                            cm13FolderSource === 'zip'
                              ? 'bg-white dark:bg-slate-900 text-teal-700 dark:text-teal-300 shadow-2xs'
                              : 'text-slate-600 dark:text-slate-400 hover:text-slate-900'
                          }`}
                        >
                          Zip Archive
                        </button>
                      </div>
                    </div>

                    {cm13FolderSource === 'folder' ? (
                      <DirectoryPicker
                        label=""
                        value={inputs.cm13_folder?.endsWith('.zip') ? '' : inputs.cm13_folder}
                        onChange={(val) => handleInputChange('cm13_folder', val)}
                        allowFileUpload={true}
                      />
                    ) : (
                      <FileDropzone
                        id="cm13_zip_upload"
                        accept=".zip"
                        filePath={inputs.cm13_folder?.endsWith('.zip') ? inputs.cm13_folder : ''}
                        uploading={uploadingField === 'cm13_folder'}
                        onFileSelect={(file) => handleFileUpload(file, 'cm13_folder')}
                        onRemove={() => handleInputChange('cm13_folder', '')}
                      />
                    )}
                  </div>

                  <DirectoryPicker
                    label="Output Directory"
                    tooltip="Local folder where imported concept summaries and generated config files will be saved."
                    value={inputs.cm13_output_dir}
                    onChange={(val) => handleInputChange('cm13_output_dir', val)}
                  />
                </div>

                {/* Balanced Import Options */}
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3 items-start">
                  <OptionCard
                    id="cm13-add-to-obs-templates"
                    title="Add to Observation Templates"
                    tooltip="Appends imported top-level sets while preserving existing templates."
                    checked={Boolean(inputs.cm13_add_to_obs_templates)}
                    onChange={(e) => handleInputChange('cm13_add_to_obs_templates', e.target.checked)}
                  />
                  <OptionCard
                    id="cm13-deploy-configs-ssh"
                    title="Deploy Configs via SSH"
                    tooltip="Backs up and deploys app.json & formConditions.js on Live Apply. Even when unchecked, merged clinical configs are saved in your local output ZIP."
                    badge={sshReady || isCm13LocalWindowsDocker ? 'Target Ready' : 'Not Configured'}
                    badgeVariant={sshReady || isCm13LocalWindowsDocker ? 'primary' : 'warning'}
                    checked={Boolean(inputs.cm13_deploy_configs_ssh)}
                    onChange={(e) => handleInputChange('cm13_deploy_configs_ssh', e.target.checked)}
                    footer={
                      sshReady || isCm13LocalWindowsDocker ? (
                        <span className="font-mono text-[10px]">
                          Target:{' '}
                          {savedSshConn?.local_windows_docker && !savedSshConn?.has_secret
                            ? `Local Windows Docker (${savedSshConn.base_url})`
                            : `${savedSshConn?.username || 'root'} @ ${savedSshConn?.base_url}`}
                        </span>
                      ) : (
                        <span>
                          Configure <Link to="/settings" className="underline font-semibold text-teal-700 dark:text-teal-300">Bahmni Server (SSH) in Settings</Link> to auto-deploy.
                        </span>
                      )
                    }
                  />
                </div>

                {/* When a pre-existing form shares the same name */}
                <div className="space-y-2">
                  <FieldLabel
                    label="When an existing form with the same name is found"
                    tooltip="Controls what CM-13 does to pre-existing Forms 1.0 (All Observation Templates) or Form Builder (Forms 2.0) forms replaced by a differing incoming form. Identical reused forms are never locked or archived."
                  />
                  <div className="grid grid-cols-1 md:grid-cols-3 gap-3 items-stretch">
                    <OptionCard
                      id="cm13-existing-form-keep"
                      title="Do nothing to existing forms"
                      description="Default: adds the new form with the 'form' suffix and leaves existing forms untouched."
                      checked={(inputs.cm13_existing_form_policy || 'keep') === 'keep'}
                      onChange={() => handleInputChange('cm13_existing_form_policy', 'keep')}
                    />
                    <OptionCard
                      id="cm13-existing-form-readonly-ui"
                      title="Keep published & lock read-only (UI guard)"
                      description="Option A: keeps old forms in All Observation Templates / Form Builder so history stays in Patient Chart, and deploys a UI guard in formConditions.js blocking new entry and edit."
                      badge="History stays in place"
                      badgeVariant="primary"
                      checked={inputs.cm13_existing_form_policy === 'readonly_ui'}
                      onChange={() => handleInputChange('cm13_existing_form_policy', 'readonly_ui')}
                    />
                    <OptionCard
                      id="cm13-existing-form-archive-dashboard"
                      title="Archive & keep history on dashboard"
                      description="Option B: removes old Forms 1.0 from All Observation Templates (concepts stay active), retires old Forms 2.0, and adds read-only dashboard.json history widgets (with backup)."
                      badge="No custom JS"
                      badgeVariant="info"
                      checked={inputs.cm13_existing_form_policy === 'archive_dashboard'}
                      onChange={() => handleInputChange('cm13_existing_form_policy', 'archive_dashboard')}
                    />
                  </div>

                  {/* Suspected similar-name forms scanner & checklist + standalone apply for already-integrated EMRs */}
                  {(inputs.cm13_existing_form_policy || 'keep') !== 'keep' && (
                    <div className="mt-3 p-3.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/80 dark:bg-slate-900/60 space-y-3">
                      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                        <div>
                          <div className="text-xs font-bold text-slate-800 dark:text-slate-100">
                            Review Exact &amp; Suspected Similar Forms
                          </div>
                          <div className="text-[11px] text-slate-600 dark:text-slate-400">
                            Scans live <code>All Observation Templates</code> &amp; Form Builder forms for exact and fuzzy-similar names (e.g., <em>APH chart</em> ↔ <em>APH folloup sheet</em>). Tick only the forms that should be treated as duplicates.
                          </div>
                        </div>
                        <div className="flex flex-wrap items-center gap-2 shrink-0">
                          <Button
                            type="button"
                            variant="secondary"
                            size="sm"
                            onClick={handleScanSimilarForms}
                            disabled={simScanning || isRunning}
                            icon={<Search className="w-3.5 h-3.5" />}
                          >
                            {simScanning ? 'Scanning…' : 'Scan Existing & Similar Forms'}
                          </Button>
                          {simScanResult && (
                            <Button
                              type="button"
                              variant="primary"
                              size="sm"
                              onClick={handleApplyExistingFormsOnly}
                              disabled={isViewer || getAllSelectedSimForms(true).length === 0 || isRunning}
                              title="For hospitals that already integrated IMNID forms: applies Option A or Option B to ticked forms without importing concepts or creating duplicates."
                            >
                              Apply to Selected Only ({getAllSelectedSimForms(true).length})
                            </Button>
                          )}
                        </div>
                      </div>

                      {simScanResult && (
                        <div className="space-y-3 pt-2 border-t border-slate-200 dark:border-slate-700/80">
                          {(simScanResult.warnings || []).map((w, i) => (
                            <div key={i} className="text-[11px] text-amber-800 dark:text-amber-200 bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800/60 rounded-lg px-2.5 py-1.5">
                              {w}
                            </div>
                          ))}

                          {/* Exact matches */}
                          {(simScanResult.exact_matches || []).length > 0 && (
                            <div className="space-y-1.5">
                              <div className="text-[11px] font-bold uppercase tracking-wider text-teal-700 dark:text-teal-300">
                                Exact Matches ({simScanResult.exact_matches.length}) — pre-selected
                              </div>
                              <div className="max-h-40 overflow-y-auto divide-y divide-slate-200/70 dark:divide-slate-800 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950">
                                {simScanResult.exact_matches.map((m) => {
                                  const k = simFormKey(m);
                                  return (
                                    <label key={k} className="flex items-center gap-2.5 px-3 py-1.5 text-xs cursor-pointer hover:bg-slate-50 dark:hover:bg-slate-900">
                                      <input
                                        type="checkbox"
                                        checked={Boolean(simSelectedKeys[k])}
                                        onChange={(e) => setSimSelectedKeys((prev) => ({ ...prev, [k]: e.target.checked }))}
                                        className="rounded border-slate-300 text-teal-600 focus:ring-teal-500"
                                      />
                                      <span className="font-semibold text-slate-900 dark:text-slate-100">{m.existing_name}</span>
                                      <span className="text-[10px] px-1.5 py-0.5 rounded bg-teal-50 dark:bg-teal-950/70 text-teal-700 dark:text-teal-300 border border-teal-200/70 dark:border-teal-800">
                                        {m.source === 'obs_templates' ? 'Obs Templates' : 'Form Builder'}
                                      </span>
                                      <span className="text-[11px] text-slate-500 dark:text-slate-400 ml-auto truncate">
                                        ↔ {m.imnid_form}
                                      </span>
                                    </label>
                                  );
                                })}
                              </div>
                            </div>
                          )}

                          {/* Suspected similar matches */}
                          <div className="space-y-1.5">
                            <div className="flex items-center justify-between gap-2">
                              <div className="text-[11px] font-bold uppercase tracking-wider text-amber-700 dark:text-amber-300">
                                Suspected Similar Names ({(simScanResult.suspected_matches || []).length}) — review &amp; tick
                              </div>
                              {(simScanResult.suspected_matches || []).length > 0 && (
                                <div className="flex items-center gap-2 text-[11px]">
                                  <button
                                    type="button"
                                    className="text-teal-700 dark:text-teal-300 hover:underline cursor-pointer"
                                    onClick={() => {
                                      setSimSelectedKeys((prev) => {
                                        const next = { ...prev };
                                        for (const m of simScanResult.suspected_matches || []) next[simFormKey(m)] = true;
                                        return next;
                                      });
                                    }}
                                  >
                                    Select all suspected
                                  </button>
                                  <span className="text-slate-300 dark:text-slate-700">|</span>
                                  <button
                                    type="button"
                                    className="text-slate-600 dark:text-slate-400 hover:underline cursor-pointer"
                                    onClick={() => {
                                      setSimSelectedKeys((prev) => {
                                        const next = { ...prev };
                                        for (const m of simScanResult.suspected_matches || []) delete next[simFormKey(m)];
                                        return next;
                                      });
                                    }}
                                  >
                                    Clear suspected
                                  </button>
                                </div>
                              )}
                            </div>
                            {(simScanResult.suspected_matches || []).length === 0 ? (
                              <div className="text-xs text-slate-500 dark:text-slate-400 px-2 py-1">
                                No suspected fuzzy matches found{inputs.cm13_folder ? '' : ' (upload/select a CM-13 folder first, or search below)'}.
                              </div>
                            ) : (
                              <div className="max-h-56 overflow-y-auto divide-y divide-slate-200/70 dark:divide-slate-800 rounded-lg border border-amber-200/80 dark:border-amber-800/60 bg-white dark:bg-slate-950">
                                {simScanResult.suspected_matches.map((m) => {
                                  const k = simFormKey(m);
                                  return (
                                    <label key={k} className="flex items-start gap-2.5 px-3 py-2 text-xs cursor-pointer hover:bg-amber-50/40 dark:hover:bg-amber-950/20">
                                      <input
                                        type="checkbox"
                                        checked={Boolean(simSelectedKeys[k])}
                                        onChange={(e) => setSimSelectedKeys((prev) => ({ ...prev, [k]: e.target.checked }))}
                                        className="mt-0.5 rounded border-slate-300 text-amber-600 focus:ring-amber-500"
                                      />
                                      <div className="min-w-0 flex-1">
                                        <div className="flex flex-wrap items-center gap-1.5">
                                          <span className="font-semibold text-slate-900 dark:text-slate-100">{m.existing_name}</span>
                                          <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300">
                                            {m.source === 'obs_templates' ? 'Obs Templates' : 'Form Builder'}
                                          </span>
                                          <span className="text-[10px] px-1.5 py-0.5 rounded bg-amber-50 dark:bg-amber-950/60 text-amber-800 dark:text-amber-200 border border-amber-200/70 dark:border-amber-800/50">
                                            {Math.round((m.score || 0) * 100)}%
                                          </span>
                                        </div>
                                        <div className="text-[11px] text-slate-500 dark:text-slate-400">
                                          Suspected match for <strong>{m.imnid_form}</strong> — {m.reason}
                                        </div>
                                      </div>
                                    </label>
                                  );
                                })}
                              </div>
                            )}
                          </div>

                          {/* Search any other existing EMR form manually */}
                          <div className="space-y-1.5">
                            <input
                              type="text"
                              value={simSearchQuery}
                              onChange={(e) => setSimSearchQuery(e.target.value)}
                              placeholder="Search any other existing EMR form to include manually…"
                              className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-1.5 text-xs text-slate-800 dark:text-slate-200 focus:outline-none focus:ring-2 focus:ring-teal-500"
                            />
                            {simSearchQuery.trim().length > 0 && (
                              <div className="max-h-40 overflow-y-auto divide-y divide-slate-200/70 dark:divide-slate-800 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950">
                                {(simScanResult.all_existing_forms || [])
                                  .filter((f) => f.name.toLowerCase().includes(simSearchQuery.trim().toLowerCase()))
                                  .slice(0, 25)
                                  .map((m) => {
                                    const k = simFormKey(m);
                                    return (
                                      <label key={k} className="flex items-center gap-2.5 px-3 py-1.5 text-xs cursor-pointer hover:bg-slate-50 dark:hover:bg-slate-900">
                                        <input
                                          type="checkbox"
                                          checked={Boolean(simSelectedKeys[k])}
                                          onChange={(e) => setSimSelectedKeys((prev) => ({ ...prev, [k]: e.target.checked }))}
                                          className="rounded border-slate-300 text-teal-600 focus:ring-teal-500"
                                        />
                                        <span className="text-slate-900 dark:text-slate-100">{m.name}</span>
                                        <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 ml-auto">
                                          {m.source === 'obs_templates' ? 'Obs Templates' : 'Form Builder'}
                                        </span>
                                      </label>
                                    );
                                  })}
                              </div>
                            )}
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                </div>

                <AdvancedOptionsPanel
                  title="Validation & API Throttling"
                  hint="Controls request pacing, batch size, latency brake, and strict set check"
                  isModified={Boolean(inputs.cm13_strict_set_check || Number(inputs.cm13_delay_ms) !== 200 || Number(inputs.cm13_batch_size) !== 100 || inputs.cm13_max_latency_ms)}
                  summaryChips={[
                    { label: 'Delay', value: `${inputs.cm13_delay_ms}ms`, modified: Number(inputs.cm13_delay_ms) !== 200 },
                    { label: 'Batch', value: inputs.cm13_batch_size, modified: Number(inputs.cm13_batch_size) !== 100 },
                    { label: 'Brake', value: inputs.cm13_max_latency_ms ? `${inputs.cm13_max_latency_ms}ms` : 'Auto', modified: Boolean(inputs.cm13_max_latency_ms) },
                    { label: 'Strict Set', value: inputs.cm13_strict_set_check ? 'ON' : 'OFF', modified: Boolean(inputs.cm13_strict_set_check) },
                  ]}
                  presets={[
                    {
                      label: 'Fast (200ms)',
                      active: Number(inputs.cm13_delay_ms) === 200 && Number(inputs.cm13_batch_size) === 100 && !inputs.cm13_strict_set_check,
                      onClick: () => setInputs((prev) => ({ ...prev, cm13_delay_ms: 200, cm13_batch_size: 100, cm13_max_latency_ms: '', cm13_strict_set_check: false })),
                    },
                    {
                      label: 'Gentle Server (500ms)',
                      active: Number(inputs.cm13_delay_ms) === 500 && Number(inputs.cm13_batch_size) === 50,
                      onClick: () => setInputs((prev) => ({ ...prev, cm13_delay_ms: 500, cm13_batch_size: 50 })),
                    },
                  ]}
                  onReset={() => setInputs((prev) => ({
                    ...prev,
                    cm13_strict_set_check: false,
                    cm13_delay_ms: 200,
                    cm13_batch_size: 100,
                    cm13_max_latency_ms: '',
                  }))}
                >
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-end">
                    <TextInput
                      label="API Delay (ms)"
                      tooltip="Delay in milliseconds between API requests."
                      type="number"
                      value={inputs.cm13_delay_ms}
                      onChange={(e) => handleInputChange('cm13_delay_ms', e.target.value)}
                    />
                    <TextInput
                      label="Batch Size"
                      tooltip="Number of concepts processed per batch."
                      type="number"
                      value={inputs.cm13_batch_size}
                      onChange={(e) => handleInputChange('cm13_batch_size', e.target.value)}
                    />
                    <TextInput
                      label="Latency Brake (ms)"
                      tooltip="Auto Latency Brake scales by server dictionary size (2500ms <25k, 4000ms 25k–50k, 5000ms ≥50k concepts) and caps pure-latency slowdowns at 4s."
                      type="number"
                      value={inputs.cm13_max_latency_ms}
                      onChange={(e) => handleInputChange('cm13_max_latency_ms', e.target.value)}
                      placeholder="Auto (2.5–5s)"
                    />
                    <OptionCard
                      id="cm13-strict-set-check"
                      title="Strict Set Check"
                      tooltip="Treat existing N/A concepts as non-sets instead of merging members."
                      checked={Boolean(inputs.cm13_strict_set_check)}
                      onChange={(e) => handleInputChange('cm13_strict_set_check', e.target.checked)}
                    />
                  </div>
                </AdvancedOptionsPanel>
              </div>
            )}

            {/* CM-15 */}
            {selectedToolId === 'cm15_legacy_dd_diff_conv' && (
              <div className="space-y-5">
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-start">
                  <FileDropzone
                    id="cm15_dd_file_upload"
                    label="DD Differences File"
                    tooltip="Excel workbook listing new or modified Data Dictionary items. Reads the 'Added (New Only)' sheet (Stage Name, Section Name, DE ID, DE Name, Data Type, Options)."
                    accept=".xlsx,.xls"
                    filePath={inputs.cm15_dd_file}
                    uploading={uploadingField === 'cm15_dd_file'}
                    onFileSelect={(file) => handleFileUpload(file, 'cm15_dd_file')}
                    onRemove={() => handleInputChange('cm15_dd_file', '')}
                  />

                  <FileDropzone
                    id="cm15_existing_concepts_upload"
                    label="Concepts Snapshot"
                    tooltip="Optional CM-11 CSV snapshot of concepts already on the target server to avoid UUID collisions."
                    accept=".csv"
                    filePath={inputs.cm15_existing_concepts_file}
                    uploading={uploadingField === 'cm15_existing_concepts_file'}
                    onFileSelect={(file) => handleFileUpload(file, 'cm15_existing_concepts_file')}
                    onRemove={() => handleInputChange('cm15_existing_concepts_file', '')}
                  />
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-start">
                  <DirectoryPicker
                    label="Output Directory"
                    tooltip="Parent folder where the generated delta concept files will be written."
                    value={inputs.cm15_output_dir}
                    onChange={(val) => handleInputChange('cm15_output_dir', val)}
                  />
                  <TextInput
                    label="Output Folder Name"
                    tooltip="Subfolder name created to store the generated delta concept files (for example, NCF_Added)."
                    value={inputs.cm15_parent_folder}
                    onChange={(e) => handleInputChange('cm15_parent_folder', e.target.value)}
                    placeholder="NCF_Added"
                  />
                </div>
              </div>
            )}

            {/* CM-16 */}
            {selectedToolId === 'cm16_legacy_config_merge' && (
              <div className="space-y-5">
                {/* Source of Existing Hospital Configs */}
                <div className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-900/40 space-y-3">
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                    <label className="block text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300">
                      1. Hospital&apos;s Existing Bahmni Configs (app.json &amp; formConditions.js)
                    </label>
                    <div className="flex flex-wrap rounded-md bg-slate-100 dark:bg-slate-800 p-0.5 border border-slate-200 dark:border-slate-700">
                      <button
                        type="button"
                        onClick={() => handleInputChange('cm16_source_mode', 'ssh')}
                        className={`px-3 py-1 text-xs font-semibold rounded transition-colors cursor-pointer ${
                          inputs.cm16_source_mode === 'ssh'
                            ? 'bg-teal-600 text-white shadow-2xs'
                            : 'text-slate-600 dark:text-slate-400 hover:text-slate-900'
                        }`}
                      >
                        SSH (Fetch, Merge &amp; Deploy)
                      </button>
                      <button
                        type="button"
                        onClick={() => handleInputChange('cm16_source_mode', 'live')}
                        className={`px-3 py-1 text-xs font-semibold rounded transition-colors cursor-pointer ${
                          inputs.cm16_source_mode === 'live'
                            ? 'bg-teal-600 text-white shadow-2xs'
                            : 'text-slate-600 dark:text-slate-400 hover:text-slate-900'
                        }`}
                      >
                        Fetch Live via HTTPS
                      </button>
                      <button
                        type="button"
                        onClick={() => handleInputChange('cm16_source_mode', 'upload')}
                        className={`px-3 py-1 text-xs font-semibold rounded transition-colors cursor-pointer ${
                          inputs.cm16_source_mode === 'upload'
                            ? 'bg-teal-600 text-white shadow-2xs'
                            : 'text-slate-600 dark:text-slate-400 hover:text-slate-900'
                        }`}
                      >
                        Upload Existing Files (Local Only)
                      </button>
                    </div>
                  </div>

                  {inputs.cm16_source_mode !== 'upload' && (
                    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 p-2.5 px-3.5 rounded-lg bg-white dark:bg-slate-900/70 border border-slate-200 dark:border-slate-800">
                      <div className="text-xs text-slate-700 dark:text-slate-300">
                        <span className="font-bold">Target Server Platform:</span>{' '}
                        <span className="text-slate-500 dark:text-slate-400">
                          {inputs.cm16_deployment_type === 'windows_docker'
                            ? 'Windows Docker Desktop (OpenSSH/PowerShell auto-discovers Windows bind mounts, Docker volumes, or containers)'
                            : inputs.cm16_deployment_type === 'docker'
                            ? 'Generic Ubuntu Docker (auto-discovers bind mounts, named volumes, or containers)'
                            : 'CentOS Bare-Metal (/var/www/bahmni_config/openmrs/apps/clinical, SELinux-safe)'}
                        </span>
                      </div>
                      <div className="flex flex-wrap rounded-lg bg-slate-100 dark:bg-slate-800 p-0.5 border border-slate-200 dark:border-slate-700 shrink-0">
                        <button
                          type="button"
                          onClick={() => {
                            handleInputChange('cm16_deployment_type', 'centos');
                            setSshTestResult(null);
                          }}
                          className={`px-2.5 py-1 text-xs font-semibold rounded-md transition-colors cursor-pointer ${
                            inputs.cm16_deployment_type === 'centos'
                              ? 'bg-teal-600 text-white shadow-2xs'
                              : 'text-slate-600 dark:text-slate-400 hover:text-slate-900'
                          }`}
                        >
                          CentOS (Bare-Metal)
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            handleInputChange('cm16_deployment_type', 'docker');
                            setSshTestResult(null);
                          }}
                          className={`px-2.5 py-1 text-xs font-semibold rounded-md transition-colors cursor-pointer ${
                            inputs.cm16_deployment_type === 'docker'
                              ? 'bg-teal-600 text-white shadow-2xs'
                              : 'text-slate-600 dark:text-slate-400 hover:text-slate-900'
                          }`}
                        >
                          Ubuntu (Docker)
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            handleInputChange('cm16_deployment_type', 'windows_docker');
                            setSshTestResult(null);
                          }}
                          className={`px-2.5 py-1 text-xs font-semibold rounded-md transition-colors cursor-pointer ${
                            inputs.cm16_deployment_type === 'windows_docker'
                              ? 'bg-teal-600 text-white shadow-2xs'
                              : 'text-slate-600 dark:text-slate-400 hover:text-slate-900'
                          }`}
                        >
                          Windows (Docker)
                        </button>
                      </div>
                    </div>
                  )}

                  {inputs.cm16_source_mode === 'live' ? (
                    <div className="space-y-3">
                      <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-start">
                        <Select
                          label="Saved Server Connection"
                          tooltip="Reads /bahmni_config/openmrs/apps/clinical/app.json and formConditions.js live over HTTPS from the selected saved server connection."
                          value={inputs.cm16_server_type}
                          onChange={(e) => handleInputChange('cm16_server_type', e.target.value)}
                          options={[
                            { value: 'bahmni', label: 'Bahmni 0.93 (Saved Connection)' },
                            { value: 'openmrs', label: 'OpenMRS Connection' },
                          ]}
                        />

                        <TextInput
                          label="Custom Bahmni URL"
                          tooltip="Leave blank to use the saved Bahmni connection URL, or enter another hospital's Bahmni IP/URL for this run."
                          value={inputs.cm16_base_url}
                          onChange={(e) => handleInputChange('cm16_base_url', e.target.value)}
                          placeholder="e.g. https://172.16.75.128"
                        />
                      </div>

                      {sshReady || isCm16LocalWindowsDocker ? (
                        <div
                          className={`p-3 rounded-xl border border-l-[3px] transition-all space-y-2.5 ${
                            inputs.cm16_live_ssh_deploy
                              ? 'border-amber-200/90 dark:border-amber-800/70 border-l-amber-500 bg-amber-50/40 dark:bg-amber-950/25'
                              : 'border-slate-200 dark:border-slate-800 border-l-teal-500 bg-slate-50/80 dark:bg-slate-900/50'
                          }`}
                        >
                          <div className="flex items-center justify-between gap-3">
                            <div>
                              <span
                                className={`text-xs font-bold ${
                                  inputs.cm16_live_ssh_deploy
                                    ? 'text-amber-800 dark:text-amber-300'
                                    : 'text-teal-800 dark:text-teal-300'
                                }`}
                              >
                                {inputs.cm16_live_ssh_deploy
                                  ? `⚠️ Deploy Merged Configs to Server (${platformLabel(inputs.cm16_deployment_type)}) After HTTP(S) Merge`
                                  : isDockerMode(inputs.cm16_deployment_type)
                                  ? `🛡️ Local Merge Only (HTTP(S) Cannot Write to ${platformLabel(inputs.cm16_deployment_type)} Without SSH/Docker)`
                                  : '🛡️ Local Merge Only (HTTPS Cannot Write to CentOS Without SSH)'}
                              </span>
                              <p className="text-[11px] text-slate-600 dark:text-slate-400 mt-0.5">
                                {inputs.cm16_live_ssh_deploy
                                  ? isCm16LocalWindowsDocker && !savedSshConn?.has_secret
                                    ? 'Uses direct Local Windows Docker mode (no SSH password required) to auto-discover, back up originals, deploy, and auto-rollback on validation errors.'
                                    : isDockerMode(inputs.cm16_deployment_type)
                                    ? `Uses saved SSH (${savedSshConn?.username || (inputs.cm16_deployment_type === 'windows_docker' ? 'Administrator' : 'root')} @ ${savedSshConn?.base_url || 'localhost'}) to auto-discover the Docker mount/volume/container, back up originals, deploy, and verify HTTP(S).`
                                    : `Apache serves /bahmni_config/ read-only over HTTPS. Uses saved SSH (${savedSshConn?.username || 'root'} @ ${savedSshConn?.base_url || savedBahmniHostLabel}) to back up originals, deploy, and verify HTTP 200.`
                                  : 'Saves merged files locally only. Enable this toggle to apply them directly to the Bahmni server via SSH.'}
                              </p>
                            </div>
                            <label className="relative inline-flex items-center cursor-pointer shrink-0">
                              <input
                                type="checkbox"
                                className="sr-only peer"
                                checked={inputs.cm16_live_ssh_deploy}
                                onChange={(e) => handleInputChange('cm16_live_ssh_deploy', e.target.checked)}
                              />
                              <div className="w-11 h-6 bg-slate-300 peer-focus:outline-none rounded-full peer dark:bg-slate-700 peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-slate-300 after:border after:rounded-full after:h-5 after:w-5 after:transition-all dark:border-slate-600 peer-checked:bg-amber-600"></div>
                            </label>
                          </div>
                          {inputs.cm16_live_ssh_deploy && (
                            <div className={`grid grid-cols-1 ${isDockerMode(inputs.cm16_deployment_type) ? 'md:grid-cols-2' : ''} gap-2.5 pt-2 border-t border-amber-200/70 dark:border-amber-800/60`}>
                              {isDockerMode(inputs.cm16_deployment_type) && (
                                <TextInput
                                  label="Container Override"
                                  tooltip="Optional Docker container name if Bahmni runs inside a custom container."
                                  value={inputs.cm16_docker_container}
                                  onChange={(e) => handleInputChange('cm16_docker_container', e.target.value)}
                                  placeholder="Blank = Auto-Discover container"
                                />
                              )}
                              <TextInput
                                label="Config Path Override"
                                tooltip="Optional server directory path where Bahmni clinical configuration files are stored."
                                value={inputs.cm16_ssh_remote_dir}
                                onChange={(e) => handleInputChange('cm16_ssh_remote_dir', e.target.value)}
                                placeholder={
                                  inputs.cm16_deployment_type === 'windows_docker'
                                    ? 'Blank = Auto-Discover (or C:\\bahmni-config\\openmrs\\apps\\clinical)'
                                    : inputs.cm16_deployment_type === 'docker'
                                    ? 'Blank = Auto-Discover mount/volume'
                                    : 'Blank = /var/www/bahmni_config/openmrs/apps/clinical'
                                }
                              />
                            </div>
                          )}
                        </div>
                      ) : (
                        <div className="p-2.5 rounded-lg bg-amber-50/55 dark:bg-amber-950/25 border border-amber-200/90 dark:border-amber-800/70 border-l-[3px] border-l-amber-500 text-[11px] text-amber-900 dark:text-amber-200">
                          <strong>Note:</strong> Apache serves <code className="text-[11px]">/bahmni_config/</code> read-only over HTTPS — HTTPS mode saves merged files locally unless{' '}
                          <Link to="/settings" className="underline font-bold">
                            Bahmni Server (SSH) is configured in Settings &amp; Connections
                          </Link>
                          .
                        </div>
                      )}
                    </div>
                  ) : inputs.cm16_source_mode === 'ssh' ? (
                    <div className="space-y-4">
                      {/* Saved Vault SSH Connection Banner */}
                      <div className={`flex flex-col sm:flex-row sm:items-center justify-between gap-3 p-3.5 rounded-xl border border-l-[3px] text-xs ${
                        sshReady || isCm16LocalWindowsDocker
                          ? 'bg-slate-50/90 dark:bg-slate-850/80 border-slate-200 dark:border-slate-800 border-l-teal-500 text-slate-800 dark:text-slate-200'
                          : 'bg-amber-50/45 dark:bg-amber-950/25 border-amber-200/90 dark:border-amber-800/70 border-l-amber-500 text-amber-900 dark:text-amber-200'
                      }`}>
                        <div className="flex items-start gap-2.5">
                          <Terminal className="w-4 h-4 shrink-0 mt-0.5 text-teal-600 dark:text-teal-400" />
                          <div className="space-y-0.5">
                            <div className="font-semibold">
                              {(savedSshConn?.local_windows_docker || isCm16LocalWindowsDocker) && !savedSshConn?.has_secret
                                ? `Using Local Windows Docker (Direct): ${inputs.cm16_ssh_host?.trim() || savedSshConn?.base_url || 'localhost'}`
                                : savedSshConn?.has_secret
                                ? `Using Saved SSH Connection: ${savedSshConn.username || 'root'} @ ${savedSshConn.base_url}`
                                : 'Bahmni Server (SSH) password is not saved in Settings & Connections yet'}
                            </div>
                            <div className="text-[11px] opacity-80">
                              {(savedSshConn?.local_windows_docker || isCm16LocalWindowsDocker) && !savedSshConn?.has_secret
                                ? 'Direct local PowerShell & Docker Desktop mode — no Windows OpenSSH Server or password required.'
                                : savedSshConn?.has_secret
                                ? 'Encrypted credentials loaded automatically from Settings & Connections.'
                                : 'Configure it once in Settings & Connections, or expand the override fields below for a one-off hospital.'}
                            </div>
                          </div>
                        </div>
                        <div className="flex flex-wrap items-center gap-2 shrink-0">
                          <Button
                            type="button"
                            variant="secondary"
                            size="sm"
                            loading={sshTesting}
                            icon={<Terminal className="w-3.5 h-3.5" />}
                            onClick={handleTestSsh}
                          >
                            Test SSH
                          </Button>
                          <Link
                            to="/settings"
                            className="inline-flex items-center gap-1.5 min-h-[34px] px-2.5 py-1.5 rounded-lg bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800 font-semibold text-xs"
                          >
                            <SettingsIcon className="w-3.5 h-3.5" />
                            <span>Settings</span>
                          </Link>
                        </div>
                      </div>
                      {sshTestResult && (
                        <div
                          className={`px-3 py-2 rounded-lg border text-xs font-medium ${
                            sshTestResult.ok
                              ? 'bg-emerald-50/70 dark:bg-emerald-950/30 border-emerald-200 dark:border-emerald-800 text-emerald-700 dark:text-emerald-300'
                              : 'bg-rose-50/70 dark:bg-rose-950/30 border-rose-200 dark:border-rose-800 text-rose-600 dark:text-rose-400'
                          }`}
                        >
                          {sshTestResult.message}
                        </div>
                      )}

                      <AdvancedOptionsPanel
                        title="Per-Run SSH & Path Overrides"
                        hint="Optional one-off SSH host, credentials, Docker container, or remote config directory"
                        isOpen={Boolean(showSshOverride || (!sshReady && !isCm16LocalWindowsDocker))}
                        onToggle={() => setShowSshOverride((v) => !v)}
                        isModified={Boolean(inputs.cm16_ssh_host || inputs.cm16_ssh_port || inputs.cm16_ssh_user || inputs.cm16_ssh_password || inputs.cm16_ssh_remote_dir || inputs.cm16_docker_container)}
                        summaryChips={[
                          { label: 'Host', value: inputs.cm16_ssh_host || 'Vault Default', modified: Boolean(inputs.cm16_ssh_host) },
                          ...(isDockerMode(inputs.cm16_deployment_type)
                            ? [{ label: 'Container', value: inputs.cm16_docker_container || 'Auto', modified: Boolean(inputs.cm16_docker_container) }]
                            : []),
                          { label: 'Path', value: inputs.cm16_ssh_remote_dir ? 'Custom' : 'Auto', modified: Boolean(inputs.cm16_ssh_remote_dir) },
                        ]}
                        onReset={() => setInputs((prev) => ({
                          ...prev,
                          cm16_ssh_host: '',
                          cm16_ssh_port: '',
                          cm16_ssh_user: '',
                          cm16_ssh_password: '',
                          cm16_ssh_remote_dir: '',
                          cm16_docker_container: '',
                        }))}
                      >
                        <div className="space-y-3">
                          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                            <TextInput
                              label="SSH Host Override"
                              value={inputs.cm16_ssh_host}
                              onChange={(e) => handleInputChange('cm16_ssh_host', e.target.value)}
                              placeholder={savedSshConn?.base_url || '172.16.75.128'}
                            />
                            <TextInput
                              label="SSH Port"
                              value={String(inputs.cm16_ssh_port)}
                              onChange={(e) => handleInputChange('cm16_ssh_port', e.target.value)}
                              placeholder="22"
                            />
                            <TextInput
                              label="SSH Username"
                              value={inputs.cm16_ssh_user}
                              onChange={(e) => handleInputChange('cm16_ssh_user', e.target.value)}
                              placeholder={savedSshConn?.username || 'root'}
                            />
                          </div>

                          <div className={`grid grid-cols-1 ${isDockerMode(inputs.cm16_deployment_type) ? 'md:grid-cols-3' : 'md:grid-cols-2'} gap-4 items-start`}>
                            <TextInput
                              label="SSH Password Override"
                              tooltip="Optional SSH password override for this run. Leave blank to use the saved vault password."
                              type="password"
                              value={inputs.cm16_ssh_password}
                              onChange={(e) => handleInputChange('cm16_ssh_password', e.target.value)}
                              placeholder={
                                savedSshConn?.has_secret
                                  ? 'Leave blank to use saved password'
                                  : 'Enter SSH password'
                              }
                              autoComplete="new-password"
                            />
                            <TextInput
                              label="Config Path"
                              tooltip="Optional folder path on the Bahmni server where clinical configuration files live."
                              value={inputs.cm16_ssh_remote_dir}
                              onChange={(e) => handleInputChange('cm16_ssh_remote_dir', e.target.value)}
                              placeholder={
                                inputs.cm16_deployment_type === 'windows_docker'
                                  ? 'Auto-discover (or C:\\bahmni-config\\...)'
                                  : inputs.cm16_deployment_type === 'docker'
                                  ? 'Auto-discover mount/volume'
                                  : '/var/www/bahmni_config/openmrs/apps/clinical'
                              }
                            />
                            {isDockerMode(inputs.cm16_deployment_type) && (
                              <TextInput
                                label="Container Name"
                                tooltip="Optional Docker container name if your Bahmni server uses a custom container."
                                value={inputs.cm16_docker_container}
                                onChange={(e) => handleInputChange('cm16_docker_container', e.target.value)}
                                placeholder="Leave blank to auto-discover"
                              />
                            )}
                          </div>
                        </div>
                      </AdvancedOptionsPanel>

                      {/* Full-width SSH Safety Toggle */}
                      <OptionCard
                        id="cm16-ssh-deploy-toggle"
                        title={
                          inputs.cm16_ssh_deploy
                            ? 'Deploy Merged Configs via SSH (with Remote Backup)'
                            : 'Safe SSH Dry-Run (Fetch & Merge Locally Only)'
                        }
                        tooltip={
                          inputs.cm16_ssh_deploy
                            ? isDockerMode(inputs.cm16_deployment_type)
                              ? `Auto-discovers Docker mount/volume/container, backs up originals on ${inputs.cm16_deployment_type === 'windows_docker' ? 'Windows' : 'Ubuntu'} host, deploys safely, and verifies JSON + HTTP(S).`
                              : 'Creates timestamped CentOS backup, writes in-place (SELinux-safe), and verifies JSON + HTTP 200.'
                            : 'Reads server configs via SSH and produces merged files locally without modifying the remote server.'
                        }
                        badge={inputs.cm16_ssh_deploy ? 'Live Deploy' : 'Dry-Run'}
                        badgeVariant={inputs.cm16_ssh_deploy ? 'warning' : 'neutral'}
                        checked={Boolean(inputs.cm16_ssh_deploy)}
                        onChange={(e) => handleInputChange('cm16_ssh_deploy', e.target.checked)}
                      />
                    </div>
                  ) : (
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                      <FileDropzone
                        id="cm16_existing_app_upload"
                        label="Hospital app.json"
                        tooltip="Upload the hospital's existing app.json file when merging configurations offline."
                        accept=".json"
                        filePath={inputs.cm16_existing_app_file}
                        uploading={uploadingField === 'cm16_existing_app_file'}
                        onFileSelect={(file) => handleFileUpload(file, 'cm16_existing_app_file')}
                        onRemove={() => handleInputChange('cm16_existing_app_file', '')}
                        helperText="Drop existing /bahmni_config/openmrs/apps/clinical/app.json"
                      />
                      <FileDropzone
                        id="cm16_existing_fc_upload"
                        label="Hospital formConditions.js"
                        tooltip="Upload the hospital's existing formConditions.js skip-logic file for offline merging."
                        accept=".js"
                        filePath={inputs.cm16_existing_fc_file}
                        uploading={uploadingField === 'cm16_existing_fc_file'}
                        onFileSelect={(file) => handleFileUpload(file, 'cm16_existing_fc_file')}
                        onRemove={() => handleInputChange('cm16_existing_fc_file', '')}
                        helperText="Drop existing /bahmni_config/openmrs/apps/clinical/formConditions.js"
                      />
                    </div>
                  )}
                </div>

                {/* Source of Generated IMNID Configs */}
                <div className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-900/40 space-y-3">
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                    <label className="block text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300">
                      2. Generated IMNID Config Files (from CM-13) &amp; Output Directory
                    </label>
                    <div className="flex rounded-md bg-slate-100 dark:bg-slate-800 p-0.5 border border-slate-200 dark:border-slate-700">
                      <button
                        type="button"
                        onClick={() => setCm16GeneratedSource('zip')}
                        className={`px-3 py-1 text-xs font-semibold rounded transition-colors cursor-pointer ${
                          cm16GeneratedSource === 'zip'
                            ? 'bg-teal-600 text-white shadow-2xs'
                            : 'text-slate-600 dark:text-slate-400 hover:text-slate-900'
                        }`}
                      >
                        CM-13 Result ZIP
                      </button>
                      <button
                        type="button"
                        onClick={() => setCm16GeneratedSource('files')}
                        className={`px-3 py-1 text-xs font-semibold rounded transition-colors cursor-pointer ${
                          cm16GeneratedSource === 'files'
                            ? 'bg-teal-600 text-white shadow-2xs'
                            : 'text-slate-600 dark:text-slate-400 hover:text-slate-900'
                        }`}
                      >
                        Individual Files
                      </button>
                    </div>
                  </div>

                  <div className={`grid grid-cols-1 ${cm16GeneratedSource === 'zip' ? 'lg:grid-cols-2' : 'lg:grid-cols-3'} gap-4 items-start`}>
                    {cm16GeneratedSource === 'zip' ? (
                      <FileDropzone
                        id="cm16_generated_zip_upload"
                        label="CM-13 Result ZIP"
                        tooltip="ZIP archive from CM-13 containing generated conceptSetUI.json and formConditions.js files."
                        accept=".zip"
                        filePath={inputs.cm16_generated_zip_file}
                        uploading={uploadingField === 'cm16_generated_zip_file'}
                        onFileSelect={(file) => handleFileUpload(file, 'cm16_generated_zip_file')}
                        onRemove={() => handleInputChange('cm16_generated_zip_file', '')}
                        helperText="Drop legacy21_import_result_*.zip (auto-extracts config/conceptSetUI.json and config/formConditions.js)"
                      />
                    ) : (
                      <>
                        <FileDropzone
                          id="cm16_generated_ui_upload"
                          label="Generated conceptSetUI.json"
                          accept=".json"
                          filePath={inputs.cm16_generated_ui_file}
                          uploading={uploadingField === 'cm16_generated_ui_file'}
                          onFileSelect={(file) => handleFileUpload(file, 'cm16_generated_ui_file')}
                          onRemove={() => handleInputChange('cm16_generated_ui_file', '')}
                          helperText="Drop generated config/conceptSetUI.json"
                        />
                        <FileDropzone
                          id="cm16_generated_fc_upload"
                          label="Generated formConditions.js"
                          accept=".js"
                          filePath={inputs.cm16_generated_fc_file}
                          uploading={uploadingField === 'cm16_generated_fc_file'}
                          onFileSelect={(file) => handleFileUpload(file, 'cm16_generated_fc_file')}
                          onRemove={() => handleInputChange('cm16_generated_fc_file', '')}
                          helperText="Drop generated config/formConditions.js"
                        />
                      </>
                    )}
                    <DirectoryPicker
                      label="Output Directory"
                      tooltip="Local folder where the merged configuration files will be saved."
                      value={inputs.cm16_output_dir}
                      onChange={(val) => handleInputChange('cm16_output_dir', val)}
                    />
                  </div>
                </div>
              </div>
            )}

            {/* CM-17: Tabular Form & Dashboard Importer */}
            {selectedToolId === 'cm17_tabular_import' && (
              <div className="space-y-5">
                {/* Import Scope & Execution Safety Controls */}
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <div className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-900/40 space-y-2">
                    <label className="block text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300">
                      Tabular Import Scope
                    </label>
                    <div className="flex gap-2">
                      <button
                        type="button"
                        onClick={() => handleInputChange('cm17_config_only', false)}
                        className={`flex-1 py-2 px-3 rounded-lg text-xs font-semibold border transition-all cursor-pointer ${
                          !inputs.cm17_config_only
                            ? 'bg-teal-600 text-white border-teal-600 shadow-xs'
                            : 'bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-300 border-slate-300 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-700'
                        }`}
                      >
                        Full Import (Concepts + Table)
                      </button>
                      <button
                        type="button"
                        onClick={() => handleInputChange('cm17_config_only', true)}
                        className={`flex-1 py-2 px-3 rounded-lg text-xs font-semibold border transition-all cursor-pointer ${
                          inputs.cm17_config_only
                            ? 'bg-teal-600 text-white border-teal-600 shadow-xs'
                            : 'bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-300 border-slate-300 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-700'
                        }`}
                      >
                        Table Configs Only
                      </button>
                    </div>
                    <p className="text-[11px] text-slate-500 dark:text-slate-400">
                      {!inputs.cm17_config_only
                        ? 'Imports concepts/sets via REST API, adds forms to All Observation Templates, and merges app.json + dashboard.json.'
                        : 'Skips concept creation and only merges/deploys app.json (allowAddMore/required) + dashboard.json table widgets.'}
                    </p>
                  </div>

                  <div className={`p-4 rounded-xl border border-l-[3px] transition-all ${
                    inputs.cm17_apply
                      ? 'border-amber-200/90 dark:border-amber-800/70 border-l-amber-500 bg-amber-50/40 dark:bg-amber-950/25'
                      : 'border-slate-200 dark:border-slate-800 border-l-teal-500 bg-slate-50/80 dark:bg-slate-900/50'
                  }`}>
                    <label className="block text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300 mb-2">
                      Execution Safety Control
                    </label>
                    <div className="flex items-center justify-between">
                      <div>
                        <span className={`text-xs font-bold ${inputs.cm17_apply ? 'text-amber-800 dark:text-amber-300' : 'text-teal-800 dark:text-teal-300'}`}>
                          {inputs.cm17_apply ? '⚠️ Live Apply Mode (Writes Enabled)' : '🛡️ Safe Dry-Run Plan Only'}
                        </span>
                        <p className="text-[11px] text-slate-600 dark:text-slate-400 mt-0.5">
                          {inputs.cm17_apply
                            ? 'Creates concepts on OpenMRS and deploys merged app.json & dashboard.json.'
                            : 'Validates package and generates merged app.json & dashboard.json previews without writing.'}
                        </p>
                      </div>
                      <label className="relative inline-flex items-center cursor-pointer">
                        <input
                          type="checkbox"
                          className="sr-only peer"
                          checked={inputs.cm17_apply}
                          onChange={(e) => handleInputChange('cm17_apply', e.target.checked)}
                        />
                        <div className="w-11 h-6 bg-slate-300 peer-focus:outline-none rounded-full peer dark:bg-slate-700 peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-slate-300 after:border after:rounded-full after:h-5 after:w-5 after:transition-all dark:border-slate-600 peer-checked:bg-amber-600"></div>
                      </label>
                    </div>
                  </div>
                </div>

                {/* Target Server & Platform */}
                <div className="flex flex-col gap-3 p-3.5 rounded-xl bg-slate-50/90 dark:bg-slate-850/80 border border-slate-200 dark:border-slate-800 border-l-[3px] border-l-teal-500 text-sm text-slate-800 dark:text-slate-200">
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                    <div className="flex items-center gap-2.5">
                      <Server className="w-5 h-5 text-teal-600 dark:text-teal-400 shrink-0" />
                      <span>
                        Target Server:{' '}
                        <strong>
                          {inputs.cm17_server_type === 'bahmni'
                            ? isDockerMode(inputs.cm17_deployment_type)
                              ? `Bahmni / OpenMRS 2.x (${platformLabel(inputs.cm17_deployment_type)})`
                              : 'Bahmni 0.93 / OpenMRS 2.x (CentOS Bare-Metal)'
                            : 'OpenMRS 3.x (Localhost)'}
                        </strong>
                      </span>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-slate-500 dark:text-slate-400 text-xs font-semibold">Platform:</span>
                      <div className="flex flex-wrap rounded-lg bg-white dark:bg-slate-900 p-0.5 border border-slate-300 dark:border-slate-700">
                        {['centos', 'docker', 'windows_docker'].map((plat) => (
                          <button
                            key={plat}
                            type="button"
                            onClick={() => handleInputChange('cm17_deployment_type', plat)}
                            className={`px-2.5 py-1 text-xs font-semibold rounded-md transition-colors cursor-pointer ${
                              inputs.cm17_deployment_type === plat
                                ? 'bg-teal-600 text-white shadow-2xs'
                                : 'text-slate-600 dark:text-slate-400 hover:text-slate-900'
                            }`}
                          >
                            {plat === 'centos' ? 'CentOS (Bare-Metal)' : plat === 'docker' ? 'Ubuntu (Docker)' : 'Windows (Docker)'}
                          </button>
                        ))}
                      </div>
                      <span className="text-slate-500 dark:text-slate-400 text-xs font-semibold ml-1">Connection:</span>
                      <select
                        value={inputs.cm17_server_type}
                        onChange={(e) => handleInputChange('cm17_server_type', e.target.value)}
                        className="bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 text-slate-800 dark:text-slate-200 rounded-lg px-3 py-1.5 text-xs font-semibold focus:outline-none focus:ring-2 focus:ring-teal-500"
                      >
                        <option value="bahmni">
                          {isDockerMode(inputs.cm17_deployment_type)
                            ? `Bahmni (Saved Connection — ${platformLabel(inputs.cm17_deployment_type)})`
                            : 'Bahmni 0.93 (Saved Connection)'}
                        </option>
                        <option value="openmrs">OpenMRS 3.x (Localhost)</option>
                      </select>
                    </div>
                  </div>

                  {renderServerPathOverrides('cm17')}
                </div>

                {/* Package ZIP / Folder + Optional Server Export Snapshot + Output Directory */}
                <div className="grid grid-cols-1 lg:grid-cols-3 gap-4 items-start">
                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between min-h-[28px]">
                      <FieldLabel
                        label="Form Package"
                        tooltip="Upload a Tabular Form ZIP package (e.g. LCG_bahmni_import.zip) or select a folder containing concepts.csv, concept_sets.csv & optional config/ snippets."
                      />
                      <div className="flex rounded-md bg-slate-100 dark:bg-slate-800 p-0.5 border border-slate-200 dark:border-slate-700">
                        <button
                          type="button"
                          onClick={() => setCm17FolderSource('zip')}
                          className={`px-2 py-0.5 text-[11px] font-semibold rounded transition-colors cursor-pointer ${
                            cm17FolderSource === 'zip'
                              ? 'bg-white dark:bg-slate-900 text-teal-700 dark:text-teal-300 shadow-2xs'
                              : 'text-slate-600 dark:text-slate-400 hover:text-slate-900'
                          }`}
                        >
                          Zip Archive
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            setCm17FolderSource('folder');
                            if (inputs.cm17_folder?.endsWith('.zip')) {
                              handleInputChange('cm17_folder', '');
                            }
                          }}
                          className={`px-2 py-0.5 text-[11px] font-semibold rounded transition-colors cursor-pointer ${
                            cm17FolderSource === 'folder'
                              ? 'bg-white dark:bg-slate-900 text-teal-700 dark:text-teal-300 shadow-2xs'
                              : 'text-slate-600 dark:text-slate-400 hover:text-slate-900'
                          }`}
                        >
                          Folder Tree
                        </button>
                      </div>
                    </div>

                    {cm17FolderSource === 'zip' ? (
                      <FileDropzone
                        id="cm17_zip_upload"
                        accept=".zip"
                        filePath={inputs.cm17_folder?.endsWith('.zip') ? inputs.cm17_folder : ''}
                        uploading={uploadingField === 'cm17_folder'}
                        onFileSelect={(file) => handleFileUpload(file, 'cm17_folder')}
                        onRemove={() => handleInputChange('cm17_folder', '')}
                      />
                    ) : (
                      <DirectoryPicker
                        label=""
                        value={inputs.cm17_folder?.endsWith('.zip') ? '' : inputs.cm17_folder}
                        onChange={(val) => handleInputChange('cm17_folder', val)}
                        allowFileUpload={true}
                      />
                    )}
                  </div>

                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between min-h-[28px]">
                      <FieldLabel
                        label="Concepts Snapshot"
                        tooltip="Optional fresh CM-11 export from this target server. Leave blank for prefixed packages like LCG. Any unexpected name clash auto-replans safely."
                      />
                    </div>
                    <FileDropzone
                      id="cm17_export_upload"
                      accept=".csv"
                      filePath={inputs.cm17_export_file}
                      uploading={uploadingField === 'cm17_export_file'}
                      onFileSelect={(file) => handleFileUpload(file, 'cm17_export_file')}
                      onRemove={() => handleInputChange('cm17_export_file', '')}
                    />
                  </div>

                  <DirectoryPicker
                    label="Output Directory"
                    tooltip="Local folder where generated package files and merged configs will be saved."
                    value={inputs.cm17_output_dir}
                    onChange={(val) => handleInputChange('cm17_output_dir', val)}
                  />
                </div>

                {/* Table View & Dashboard Layout Configuration */}
                <div className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-900/40 space-y-3">
                  <FieldLabel
                    label="Tabular View & Dashboard Placement"
                    tooltip="Configures HTML Grid, Forms 2.0, and dashboard.json placement for tabular forms."
                    className="text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300 select-none"
                  />
                  <div className="pt-2 border-t border-slate-200/80 dark:border-slate-800">
                    <div
                      className={`grid grid-cols-1 ${
                        inputs.cm17_dashboard_tab_placement === 'dedicated' || inputs.cm17_dashboard_tab_placement === 'both'
                          ? 'md:grid-cols-3'
                          : 'md:grid-cols-2'
                      } gap-4 items-start`}
                    >
                      <Select
                        label="Widget Mode"
                        tooltip="Interactive mode embeds a live auto-updating table (WHO LCG or generic tabular chart) directly inside Consultation → Observations when opening the form, updates live as values are entered, and builds Forms 2.0 bundles."
                        value={inputs.cm17_table_widget_mode}
                        onChange={(e) => handleInputChange('cm17_table_widget_mode', e.target.value)}
                        options={[
                          { value: 'interactive_html', label: 'Interactive Table Grid / WHO LCG + Forms 2.0 (Recommended)' },
                          { value: 'interactive_both', label: 'Interactive Table Grid + obsToObsFlowSheet + Forms 2.0' },
                          { value: 'primary', label: 'Standard obsToObsFlowSheet + Forms 2.0' },
                          { value: 'fallback', label: 'Fallback flowSheet (By Encounters)' },
                          { value: 'both', label: 'Both Standard Widgets (obsToObsFlowSheet + flowSheet)' },
                        ]}
                      />
                      <Select
                        label="Table Placement"
                        tooltip="Choose where the live tabular view is displayed in Bahmni."
                        value={inputs.cm17_dashboard_tab_placement}
                        onChange={(e) => handleInputChange('cm17_dashboard_tab_placement', e.target.value)}
                        options={[
                          { value: 'observations', label: 'Inside Consultation → Observations Only (Recommended)' },
                          { value: 'dedicated', label: 'Dedicated Patient Dashboard Tab (+ Live in Observations)' },
                          { value: 'general', label: 'General Patient Dashboard Tab (+ Live in Observations)' },
                          { value: 'both', label: 'Both Dashboard Tabs (+ Live in Observations)' },
                        ]}
                      />
                      {(inputs.cm17_dashboard_tab_placement === 'dedicated' || inputs.cm17_dashboard_tab_placement === 'both') && (
                        <TextInput
                          label="Tab Title"
                          tooltip="Optional custom display title shown for this dashboard tab inside Bahmni."
                          value={inputs.cm17_dedicated_tab_title}
                          onChange={(e) => handleInputChange('cm17_dedicated_tab_title', e.target.value)}
                          placeholder="Blank = auto-use widget title (e.g. WHO Labour Care Guide)"
                        />
                      )}
                    </div>
                  </div>
                </div>

                {/* Balanced 3+2 Options Grid + Wide SSH Deploy */}
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3 items-stretch">
                  <OptionCard
                    id="cm17-add-to-obs-templates"
                    title="Add to Observation Templates"
                    tooltip="Includes imported form(s) in All Observation Templates."
                    disabled={inputs.cm17_config_only}
                    checked={Boolean(inputs.cm17_add_to_obs_templates)}
                    onChange={(e) => handleInputChange('cm17_add_to_obs_templates', e.target.checked)}
                  />
                  <OptionCard
                    id="cm17-auto-allow-decimal"
                    title="Auto-Enable Allow Decimal"
                    tooltip="Sets Allow Decimal on decimal numeric concepts (e.g. Temp 36.5 °C)."
                    disabled={inputs.cm17_config_only}
                    checked={Boolean(inputs.cm17_auto_allow_decimal)}
                    onChange={(e) => handleInputChange('cm17_auto_allow_decimal', e.target.checked)}
                  />
                  <OptionCard
                    id="cm17-native-tabular-obs"
                    title="Native Observations Table"
                    tooltip="Sets isTabular + allowAddMore in app.json for table entry in Consultation → Observations with compact dropdowns for coded cells."
                    checked={Boolean(inputs.cm17_enable_native_tabular_obs)}
                    onChange={(e) => handleInputChange('cm17_enable_native_tabular_obs', e.target.checked)}
                  />
                  <OptionCard
                    id="cm17-publish-forms2"
                    title="Auto-Publish Forms 2.0"
                    tooltip="Publishes Form Builder JSON on Live Apply when Form Builder is installed; safely skips if unavailable."
                    checked={Boolean(inputs.cm17_publish_forms2)}
                    onChange={(e) => handleInputChange('cm17_publish_forms2', e.target.checked)}
                  />
                  <OptionCard
                    className="lg:col-span-2"
                    id="cm17-deploy-configs-ssh"
                    title="Deploy Configs via SSH"
                    tooltip="Backs up & deploys app.json, dashboard.json & customDisplayControl. When disabled, merged files are still saved inside the local output ZIP."
                    badge={sshReady || isCm17LocalWindowsDocker ? 'Target Ready' : 'Not Configured'}
                    badgeVariant={sshReady || isCm17LocalWindowsDocker ? 'primary' : 'warning'}
                    checked={Boolean(inputs.cm17_deploy_configs_ssh)}
                    onChange={(e) => handleInputChange('cm17_deploy_configs_ssh', e.target.checked)}
                    footer={
                      sshReady || isCm17LocalWindowsDocker ? (
                        <span className="font-mono text-[10px]">
                          Target:{' '}
                          {(savedSshConn?.local_windows_docker || isCm17LocalWindowsDocker) && !savedSshConn?.has_secret
                            ? `Local Windows Docker (${savedSshConn?.base_url || 'localhost'})`
                            : `${savedSshConn?.username || 'root'} @ ${savedSshConn?.base_url}`}
                        </span>
                      ) : (
                        <span>
                          Configure <Link to="/settings" className="underline font-semibold text-teal-700 dark:text-teal-300">Bahmni Server (SSH) in Settings</Link> to auto-deploy.
                        </span>
                      )
                    }
                  />
                </div>
              </div>
            )}

            {/* CM-21: Unlock Read-Only Forms */}
            {selectedToolId === 'cm21_unlock_readonly_forms' && (
              <div className="space-y-5">
                <div className="flex flex-col gap-3 p-3.5 rounded-xl bg-slate-50/90 dark:bg-slate-850/80 border border-slate-200 dark:border-slate-800 border-l-[3px] border-l-teal-500 text-sm text-slate-800 dark:text-slate-200">
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                    <div className="flex items-center gap-2.5">
                      <Unlock className="w-5 h-5 text-teal-600 dark:text-teal-400 shrink-0" />
                      <span>
                        Target Server:{' '}
                        <strong>
                          {isDockerMode(inputs.cm21_deployment_type)
                            ? `Bahmni / OpenMRS 2.x (${platformLabel(inputs.cm21_deployment_type)})`
                            : 'Bahmni 0.93 / OpenMRS 2.x (CentOS Bare-Metal)'}
                        </strong>
                      </span>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-slate-500 dark:text-slate-400 text-xs font-semibold">Platform:</span>
                      <div className="flex flex-wrap rounded-lg bg-white dark:bg-slate-900 p-0.5 border border-slate-300 dark:border-slate-700">
                        {[
                          { value: 'centos', label: 'CentOS (Bare-Metal)' },
                          { value: 'docker', label: 'Ubuntu (Docker)' },
                          { value: 'windows_docker', label: 'Windows (Docker)' },
                        ].map((opt) => (
                          <button
                            key={opt.value}
                            type="button"
                            onClick={() => handleInputChange('cm21_deployment_type', opt.value)}
                            className={`px-2.5 py-1 text-xs font-semibold rounded-md transition-colors cursor-pointer ${
                              inputs.cm21_deployment_type === opt.value
                                ? 'bg-teal-600 text-white shadow-2xs'
                                : 'text-slate-600 dark:text-slate-400 hover:text-slate-900'
                            }`}
                          >
                            {opt.label}
                          </button>
                        ))}
                      </div>
                    </div>
                  </div>
                  <p className="text-xs text-slate-600 dark:text-slate-400">
                    Fetches forms currently locked by CM-13 Option A inside <code>formConditions.js</code> and{' '}
                    <code>customDisplayControl/js/customControl.js</code>. Tick the forms you want to unlock so clinicians
                    can enter new data and edit saved records again. All other locked forms, hospital rules, and skip logic remain untouched.
                  </p>
                </div>

                {/* Fetch & Checklist Panel */}
                <div className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-900/40 space-y-3">
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                    <div>
                      <div className="text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300">
                        Read-Only Forms on Server
                      </div>
                      <div className="text-[11px] text-slate-500 dark:text-slate-400">
                        Read-only fetch — makes zero changes until you click Unlock.
                      </div>
                    </div>
                    <Button
                      type="button"
                      variant="secondary"
                      size="sm"
                      onClick={handleFetchReadonlyForms}
                      disabled={cm21Fetching || isRunning}
                      icon={<Search className="w-3.5 h-3.5" />}
                    >
                      {cm21Fetching ? 'Fetching…' : 'Fetch Read-Only Forms'}
                    </Button>
                  </div>

                  {cm21FetchResult && (
                    <div className="space-y-3 pt-2 border-t border-slate-200 dark:border-slate-700/80">
                      <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-600 dark:text-slate-400">
                        <span>
                          Loaded via <strong className="uppercase">{cm21FetchResult.source}</strong>
                        </span>
                        {(cm21FetchResult.sources_checked || []).map((srcName) => (
                          <span
                            key={srcName}
                            className="px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 font-mono text-[10px]"
                          >
                            {srcName}
                          </span>
                        ))}
                        {!cm21FetchResult.ssh_available && (
                          <span className="px-1.5 py-0.5 rounded bg-amber-50 dark:bg-amber-950/60 text-amber-800 dark:text-amber-200 border border-amber-200 dark:border-amber-800/60">
                            SSH not configured — preview ZIP only
                          </span>
                        )}
                      </div>

                      {(cm21FetchResult.warnings || []).map((w, i) => (
                        <div
                          key={i}
                          className="text-[11px] text-amber-800 dark:text-amber-200 bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800/60 rounded-lg px-2.5 py-1.5"
                        >
                          {w}
                        </div>
                      ))}

                      {Array.isArray(cm21FetchResult.lock_after_hours_forms) &&
                        cm21FetchResult.lock_after_hours_forms.length > 0 && (
                          <div className="text-[11px] text-sky-900 dark:text-sky-200 bg-sky-50 dark:bg-sky-950/40 border border-sky-200 dark:border-sky-800/60 rounded-lg px-2.5 py-2">
                            <strong>Note:</strong> This server&apos;s <code>customControl.js</code> also contains custom hospital{' '}
                            <code>LOCK_AFTER_HOURS</code> time-lock rules for:{' '}
                            <strong>{cm21FetchResult.lock_after_hours_forms.join(', ')}</strong>. CM-21 never modifies those hospital rules automatically.
                          </div>
                        )}

                      {(cm21FetchResult.locked_forms || []).length === 0 ? (
                        <div className="text-xs text-slate-600 dark:text-slate-400 py-2">
                          No forms are currently locked read-only by CM-13 Option A on this server.
                        </div>
                      ) : (
                        <>
                          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                            <input
                              type="text"
                              value={cm21SearchQuery}
                              onChange={(e) => setCm21SearchQuery(e.target.value)}
                              placeholder="Filter locked forms by name…"
                              className="flex-1 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-1.5 text-xs text-slate-800 dark:text-slate-200 focus:outline-none focus:ring-2 focus:ring-teal-500"
                            />
                            <div className="flex items-center gap-2 text-[11px] shrink-0">
                              <span className="font-semibold text-teal-700 dark:text-teal-300">
                                {getSelectedCm21Forms().length} / {cm21FetchResult.locked_forms.length} selected
                              </span>
                              <span className="text-slate-300 dark:text-slate-700">|</span>
                              <button
                                type="button"
                                className="text-teal-700 dark:text-teal-300 hover:underline cursor-pointer"
                                onClick={() => {
                                  const next = {};
                                  for (const f of cm21FetchResult.locked_forms || []) next[cm21FormKey(f)] = true;
                                  setCm21SelectedKeys(next);
                                }}
                              >
                                Select all
                              </button>
                              <span className="text-slate-300 dark:text-slate-700">|</span>
                              <button
                                type="button"
                                className="text-slate-600 dark:text-slate-400 hover:underline cursor-pointer"
                                onClick={() => setCm21SelectedKeys({})}
                              >
                                Clear all
                              </button>
                            </div>
                          </div>

                          <div className="max-h-72 overflow-y-auto divide-y divide-slate-200/70 dark:divide-slate-800 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950">
                            {(cm21FetchResult.locked_forms || [])
                              .filter((f) =>
                                !cm21SearchQuery.trim()
                                  ? true
                                  : String(f.name || '').toLowerCase().includes(cm21SearchQuery.trim().toLowerCase())
                              )
                              .map((f) => {
                                const k = cm21FormKey(f);
                                return (
                                  <label
                                    key={k}
                                    className="flex items-start gap-2.5 px-3 py-2 text-xs cursor-pointer hover:bg-teal-50/40 dark:hover:bg-teal-950/20"
                                  >
                                    <input
                                      type="checkbox"
                                      checked={Boolean(cm21SelectedKeys[k])}
                                      onChange={(e) =>
                                        setCm21SelectedKeys((prev) => ({ ...prev, [k]: e.target.checked }))
                                      }
                                      className="mt-0.5 rounded border-slate-300 text-teal-600 focus:ring-teal-500"
                                    />
                                    <div className="min-w-0 flex-1">
                                      <div className="flex flex-wrap items-center gap-1.5">
                                        <span className="font-semibold text-slate-900 dark:text-slate-100">{f.name}</span>
                                        <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300">
                                          {f.source === 'obs_templates' ? 'Obs Templates' : 'Form Builder'}
                                        </span>
                                        {(f.found_in || []).map((loc) => (
                                          <span
                                            key={loc}
                                            className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-teal-50 dark:bg-teal-950/60 text-teal-700 dark:text-teal-300 border border-teal-200/70 dark:border-teal-800/60"
                                          >
                                            {loc}
                                          </span>
                                        ))}
                                      </div>
                                      <div className="text-[11px] text-slate-500 dark:text-slate-400">
                                        {f.replacement ? (
                                          <>Previously replaced by <strong>{f.replacement}</strong></>
                                        ) : (
                                          'Read-only UI lock'
                                        )}
                                        {f.uuid ? <span className="ml-2 font-mono text-[10px] opacity-75">{f.uuid}</span> : null}
                                      </div>
                                    </div>
                                  </label>
                                );
                              })}
                          </div>
                        </>
                      )}
                    </div>
                  )}
                </div>

                {/* Output Directory & SSH Deploy Controls */}
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <DirectoryPicker
                    label="Output Folder (Backup & Unlocked Files ZIP)"
                    value={inputs.cm21_output_dir}
                    onChange={(val) => handleInputChange('cm21_output_dir', val)}
                    placeholder="/data/exports/legacy-unlock-readonly"
                  />
                  <OptionCard
                    id="cm21-deploy-ssh"
                    title="Auto-deploy unlocked configs via SSH"
                    description="Backs up formConditions.js & customControl.js remotely, deploys unlocked files, and flushes cache. Turn off to generate a preview ZIP only."
                    checked={Boolean(inputs.cm21_deploy_configs_ssh)}
                    onChange={(e) => handleInputChange('cm21_deploy_configs_ssh', e.target.checked)}
                    footer={
                      sshReady || isCm21LocalWindowsDocker ? (
                        <span className="font-mono text-[10px]">
                          Target:{' '}
                          {(savedSshConn?.local_windows_docker || isCm21LocalWindowsDocker) && !savedSshConn?.has_secret
                            ? `Local Windows Docker (${savedSshConn?.base_url || 'localhost'})`
                            : `${savedSshConn?.username || 'root'} @ ${savedSshConn?.base_url}`}
                        </span>
                      ) : (
                        <span>
                          Configure <Link to="/settings" className="underline font-semibold text-teal-700 dark:text-teal-300">Bahmni Server (SSH) in Settings</Link> to auto-deploy.
                        </span>
                      )
                    }
                  />
                </div>

                {renderServerPathOverrides('cm21')}
              </div>
            )}

            <RunSummaryBar
              items={[
                { label: 'Tool', value: currentTool.code || currentTool.name },
                ...(selectedToolId === 'cm13_legacy_import'
                  ? [
                      { label: 'Mode', value: inputs.cm13_apply ? 'Live Apply' : 'Dry-Run Plan', tone: inputs.cm13_apply ? 'warning' : 'accent' },
                      { label: 'Platform', value: platformLabel(inputs.cm13_deployment_type) },
                      { label: 'Throttling', value: `${inputs.cm13_delay_ms}ms · Batch ${inputs.cm13_batch_size}` },
                    ]
                  : selectedToolId === 'cm17_tabular_import'
                  ? [
                      { label: 'Mode', value: inputs.cm17_apply ? 'Live Apply' : 'Dry-Run Plan', tone: inputs.cm17_apply ? 'warning' : 'accent' },
                      { label: 'Platform', value: platformLabel(inputs.cm17_deployment_type) },
                      { label: 'Widget', value: inputs.cm17_table_widget_mode },
                    ]
                  : selectedToolId === 'cm16_legacy_config_merge'
                  ? [
                      { label: 'Source', value: inputs.cm16_source_mode.toUpperCase() },
                      { label: 'Platform', value: platformLabel(inputs.cm16_deployment_type) },
                    ]
                  : selectedToolId === 'cm21_unlock_readonly_forms'
                  ? [
                      { label: 'Mode', value: inputs.cm21_deploy_configs_ssh ? 'Unlock & Deploy' : 'Preview ZIP', tone: inputs.cm21_deploy_configs_ssh ? 'warning' : 'accent' },
                      { label: 'Platform', value: platformLabel(inputs.cm21_deployment_type) },
                      { label: 'Selected', value: `${getSelectedCm21Forms().length} form(s)` },
                    ]
                  : []),
              ]}
            />

            <div className="flex flex-wrap items-center justify-center gap-3 pt-3 border-t border-slate-100 dark:border-slate-800">
              {isRunning && (
                <Button
                  variant="danger"
                  icon={<XCircle className="w-4 h-4 mr-1.5" />}
                  onClick={cancelJob}
                >
                  Cancel Operation
                </Button>
              )}

              <Button
                variant={
                  (inputs.cm13_apply && selectedToolId === 'cm13_legacy_import') ||
                  (inputs.cm17_apply && selectedToolId === 'cm17_tabular_import') ||
                  (inputs.cm21_deploy_configs_ssh && selectedToolId === 'cm21_unlock_readonly_forms') ||
                  (selectedToolId === 'cm16_legacy_config_merge' &&
                    ((inputs.cm16_source_mode === 'ssh' && inputs.cm16_ssh_deploy) ||
                      (inputs.cm16_source_mode === 'live' && inputs.cm16_live_ssh_deploy && (sshReady || isCm16LocalWindowsDocker))))
                    ? 'warning'
                    : 'primary'
                }
                icon={<Play className="w-4 h-4 mr-1.5" />}
                loading={isRunning}
                disabled={isViewer || isRunning}
                onClick={handleRun}
              >
                {isRunning
                  ? 'Operation in Progress...'
                  : selectedToolId === 'cm13_legacy_import'
                  ? inputs.cm13_apply
                    ? inputs.cm13_deploy_configs_ssh && (sshReady || isCm13LocalWindowsDocker)
                      ? 'Execute Live Import & Deploy Configs'
                      : 'Execute Live Bulk Import'
                    : 'Run Safe Dry-Run Plan'
                  : selectedToolId === 'cm17_tabular_import'
                  ? inputs.cm17_apply
                    ? inputs.cm17_config_only
                      ? 'Apply & Deploy Table View Configs'
                      : inputs.cm17_deploy_configs_ssh && (sshReady || isCm17LocalWindowsDocker)
                      ? 'Execute Live Tabular Import & Deploy Table View'
                      : 'Execute Live Tabular Import'
                    : 'Run Safe Tabular Dry-Run Plan'
                  : selectedToolId === 'cm16_legacy_config_merge' && inputs.cm16_source_mode === 'ssh'
                  ? inputs.cm16_ssh_deploy
                    ? `Merge & Deploy (${platformLabel(inputs.cm16_deployment_type)})`
                    : 'Run Safe SSH Fetch & Merge (Dry-Run)'
                  : selectedToolId === 'cm16_legacy_config_merge' &&
                    inputs.cm16_source_mode === 'live' &&
                    inputs.cm16_live_ssh_deploy &&
                    (sshReady || isCm16LocalWindowsDocker)
                  ? 'Fetch via HTTPS, Merge & Deploy'
                  : selectedToolId === 'cm21_unlock_readonly_forms'
                  ? inputs.cm21_deploy_configs_ssh
                    ? `Unlock ${getSelectedCm21Forms().length} Form(s) & Deploy`
                    : `Generate Unlocked Preview ZIP (${getSelectedCm21Forms().length})`
                  : `Execute ${currentTool.name}`}
              </Button>
            </div>
          </CardContent>
        </Card>

        <JobPanel
          jobId={activeJobId}
          jobState={jobState}
          logs={liveLogs}
          isStreaming={isStreaming}
          onCancel={cancelJob}
          onReset={() => {
            setActiveJobId(null);
            setJobState(null);
            setLiveLogs([]);
          }}
          title="Legacy Operation Status"
        />

        {localSavedSummary && (
          <div className="p-3.5 rounded-xl bg-emerald-50 dark:bg-emerald-950/30 border border-emerald-200 dark:border-emerald-800 text-xs font-medium text-emerald-800 dark:text-emerald-200 flex items-center gap-2">
            <CheckCircle2 className="w-4 h-4 text-emerald-600 dark:text-emerald-400 shrink-0" />
            <span>{localSavedSummary}</span>
          </div>
        )}

        {(selectedToolId === 'cm13_legacy_import' || selectedToolId === 'cm16_legacy_config_merge' || selectedToolId === 'cm17_tabular_import' || selectedToolId === 'cm21_unlock_readonly_forms') &&
          jobState?.artifacts?.ssh_deployment?.ok && (
          <Card className="border-emerald-300 dark:border-emerald-800 bg-emerald-50/40 dark:bg-emerald-950/20">
            <CardHeader className="flex flex-col sm:flex-row sm:items-start justify-between gap-3">
              <div>
                <CardTitle className="text-sm text-emerald-800 dark:text-emerald-200 flex items-center gap-2">
                  <CheckCircle2 className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
                  SSH Deployment Verified on {jobState.artifacts.ssh_deployment.host}
                </CardTitle>
                <CardDescription>
                  Deployed <code className="text-xs">{(jobState.artifacts.ssh_deployment.deployed_files || []).join(', ')}</code> to{' '}
                  <code className="text-xs">{jobState.artifacts.ssh_deployment.remote_clinical_dir}</code>. Remote backup saved at{' '}
                  <code className="text-xs">{jobState.artifacts.ssh_deployment.remote_backup_dir}</code>.
                  {jobState.artifacts.ssh_deployment.http_app_status
                    ? ` HTTP check: app.json=${jobState.artifacts.ssh_deployment.http_app_status}${
                        jobState.artifacts.ssh_deployment.http_dashboard_status
                          ? `, dashboard.json=${jobState.artifacts.ssh_deployment.http_dashboard_status}`
                          : ''
                      }${
                        jobState.artifacts.ssh_deployment.http_fc_status
                          ? `, formConditions.js=${jobState.artifacts.ssh_deployment.http_fc_status}`
                          : ''
                      }${
                        jobState.artifacts.ssh_deployment.http_custom_control_status
                          ? `, customControl.js=${jobState.artifacts.ssh_deployment.http_custom_control_status}`
                          : ''
                      }.`
                    : ''}{' '}
                  Hard-refresh Bahmni Clinical Consultation (<strong>Ctrl+Shift+R</strong>).
                </CardDescription>
              </div>
              {!isViewer && jobState.artifacts.ssh_deployment.remote_backup_dir && (
                <Button
                  variant="secondary"
                  size="sm"
                  loading={rollingBack}
                  icon={<RotateCcw className="w-3.5 h-3.5 mr-1.5" />}
                  onClick={() => handleRollbackBackup(jobState.artifacts.ssh_deployment)}
                  className="shrink-0"
                >
                  Rollback to Backup
                </Button>
              )}
            </CardHeader>
          </Card>
        )}

        {(selectedToolId === 'cm13_legacy_import' || selectedToolId === 'cm16_legacy_config_merge' || selectedToolId === 'cm17_tabular_import' || selectedToolId === 'cm21_unlock_readonly_forms') &&
          Array.isArray(jobState?.artifacts?.merged_config_files) &&
          jobState.artifacts.merged_config_files.length > 0 && (
            <Card className="border-teal-300 dark:border-teal-800">
              <CardHeader>
                <CardTitle className="text-sm text-teal-800 dark:text-teal-200">
                  Ready-to-Deploy Merged Bahmni Clinical Config Files
                </CardTitle>
                <CardDescription>
                  Safely merged with this hospital&apos;s existing server configs (all existing rules, tabs, and UI settings preserved; originals saved in{' '}
                  <code className="text-xs">backup/</code>). Target clinical folder:{' '}
                  <code className="text-xs">
                    {(() => {
                      const activeDep =
                        selectedToolId === 'cm13_legacy_import'
                          ? inputs.cm13_deployment_type
                          : selectedToolId === 'cm17_tabular_import'
                          ? inputs.cm17_deployment_type
                          : inputs.cm16_deployment_type;
                      return activeDep === 'windows_docker'
                        ? '<bahmni-config>\\openmrs\\apps\\clinical\\'
                        : activeDep === 'docker'
                        ? '<bahmni-config>/openmrs/apps/clinical/'
                        : '/var/www/bahmni_config/openmrs/apps/clinical/';
                    })()}
                  </code>
                  .
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-3">
                <div className="flex flex-wrap gap-2.5">
                  {jobState.artifacts.merged_config_files.map((cf) => (
                    <Button
                      key={cf.path}
                      variant="primary"
                      size="sm"
                      icon={<Download className="w-4 h-4 mr-1.5" />}
                      onClick={() => downloadConfigFile(cf.path, cf.name)}
                    >
                      Merged {cf.name}
                    </Button>
                  ))}
                </div>
                {Array.isArray(jobState?.artifacts?.backup_config_files) &&
                  jobState.artifacts.backup_config_files.length > 0 && (
                    <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-slate-100 dark:border-slate-800">
                      <span className="text-xs text-slate-500 dark:text-slate-400">Hospital originals (backup):</span>
                      {jobState.artifacts.backup_config_files.map((bf) => (
                        <Button
                          key={bf.path}
                          variant="secondary"
                          size="sm"
                          icon={<Download className="w-3.5 h-3.5 mr-1" />}
                          onClick={() => downloadConfigFile(bf.path, `backup_${bf.name}`)}
                        >
                          {bf.name}
                        </Button>
                      ))}
                    </div>
                  )}
              </CardContent>
            </Card>
          )}

        {(selectedToolId === 'cm13_legacy_import' || selectedToolId === 'cm17_tabular_import') &&
          Array.isArray(jobState?.artifacts?.config_files) &&
          jobState.artifacts.config_files.length > 0 && (
            <Card>
              <CardHeader>
                <CardTitle className="text-sm">
                  {selectedToolId === 'cm17_tabular_import'
                    ? 'Adapted Tabular Config Snippets (Standalone)'
                    : 'Adapted IMNID Config Files (Standalone)'}
                </CardTitle>
                <CardDescription>
                  Standalone IMNID-only files adapted to this server&apos;s exact imported/reused concept names (also included inside{' '}
                  <code className="text-xs">config/</code> of the result ZIP).
                </CardDescription>
              </CardHeader>
              <CardContent>
                <div className="flex flex-wrap gap-2.5">
                  {jobState.artifacts.config_files.map((cf) => (
                    <Button
                      key={cf.path}
                      variant="secondary"
                      size="sm"
                      icon={<Download className="w-4 h-4 mr-1.5" />}
                      onClick={() => downloadConfigFile(cf.path, cf.name)}
                    >
                      {cf.name}
                    </Button>
                  ))}
                </div>
              </CardContent>
            </Card>
          )}
      </div>
    </div>
  );
};

export default Legacy21ToolsPage;
