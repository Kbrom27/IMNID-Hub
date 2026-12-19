import React, { useState, useEffect, useRef } from 'react';
import {
  Sparkles,
  Server,
  Download,
  FolderOpen,
  Layers,
  FileText,
  Upload,
  ArrowRight,
  Code,
  FileSpreadsheet,
  CheckCircle2,
  AlertTriangle,
  Play,
  RotateCcw,
  Search,
  RefreshCw,
  Pill,
  Table2,
} from 'lucide-react';
import {
  PageHeader,
  Card,
  CardHeader,
  CardTitle,
  CardDescription,
  CardContent,
  Button,
  Select,
  TextInput,
  OptionCard,
  AdvancedOptionsPanel,
  RunSummaryBar,
  JobPanel,
  ConfirmDialog,
  Alert,
  DirectoryPicker,
  FileDropzone,
  Tooltip,
  FieldLabel,
} from '../../ui';
import { useToast } from '../../ui/ToastProvider';
import { useAuth } from '../../context/AuthContext';
import { TOOLS_3X } from './schemaConstants';

/**
 * OpenMRS 3.x Concept & Form Tools Page
 * CM-01 to CM-11 utilities for concept batch conversion, imports, schema generation, and metadata verification.
 * Tools are listed at the top as an interactive navigation grid, with their forms displayed at the bottom.
 */
const Openmrs3xToolsPage = () => {
  const { authHeader, isViewer } = useAuth();
  const { showToast } = useToast();

  const [selectedToolId, setSelectedToolId] = useState('cm01_bahmni');
  const [activeJobId, setActiveJobId] = useState(null);
  const [jobState, setJobState] = useState(null);
  const [liveLogs, setLiveLogs] = useState([]);
  const [isStreaming, setIsStreaming] = useState(false);
  const [preflightResult, setPreflightResult] = useState(null);
  const [preflightLoading, setPreflightLoading] = useState(false);
  const [showConfirm, setShowConfirm] = useState(false);
  const [searchSetLoading, setSearchSetLoading] = useState(false);
  const [searchSetResults, setSearchSetResults] = useState(null);
  const [selectedSet, setSelectedSet] = useState(null);
  const [cm04Programs, setCm04Programs] = useState([]);
  const [cm04LoadingPrograms, setCm04LoadingPrograms] = useState(false);
  const [cm05ScanResult, setCm05ScanResult] = useState(null);
  const [cm05Scanning, setCm05Scanning] = useState(false);
  const [cm05ShowTree, setCm05ShowTree] = useState(false);
  const [cm06Programs, setCm06Programs] = useState([]);
  const [cm06LoadingPrograms, setCm06LoadingPrograms] = useState(false);
  const [cm06Stages, setCm06Stages] = useState([]);
  const [cm08Programs, setCm08Programs] = useState([]);
  const [cm08LoadingPrograms, setCm08LoadingPrograms] = useState(false);
  const [cm08Stages, setCm08Stages] = useState([]);
  const [cm19ScanResult, setCm19ScanResult] = useState(null);
  const [cm19Scanning, setCm19Scanning] = useState(false);
  const [cm19PublishForms, setCm19PublishForms] = useState([]);
  const [cm20ScanResult, setCm20ScanResult] = useState(null);
  const [cm20Scanning, setCm20Scanning] = useState(false);
  const [uploadingField, setUploadingField] = useState(null);

  const eventSourceRef = useRef(null);
  const cm19FolderInputRef = useRef(null);

  // Input states covering all CM-01 to CM-11 original script parameters
  const [inputs, setInputs] = useState({
    cm01_concepts_csv: '',
    cm01_sets_csv: '',
    cm01_output_dir: '/data/exports/bahmni-concepts',
    cm02_concepts_file: '',
    cm02_sets_file: '',
    cm02_output_dir: '/data/exports/concept-reports',
    cm03_concept_set_name: '',
    cm03_concept_set_uuid: '',
    cm03_output_dir: '/data/exports/concept-sets',
    cm04_source_type: 'json',
    cm04_file_path: '',
    cm04_selected_programs: [],
    cm04_output_dir: '/data/exports/dhis2-concepts',
    cm05_folder_path: '',
    cm05_output_dir: '/data/exports/bulk-import-reports',
    cm06_program_name: '',
    cm06_metadata_file: '',
    cm06_concepts_file: '',
    cm06_encounter_type: '',
    cm06_use_dictionary: false,
    cm06_data_dictionary: '',
    cm06_output_dir: '/data/schemas',
    cm07_format: 'csv',
    cm07_output_dir: '/data/exports',
    cm07_output_filename: 'openmrs_all_concepts.csv',
    cm08_program_name: '',
    cm08_metadata_file: '',
    cm08_concepts_file: '',
    cm08_encounter_type: '',
    cm08_use_dictionary: false,
    cm08_data_dictionary: '',
    cm08_output_dir: '/data/schemas/enhanced',
    cm09_forms_dir: '/data/schemas/Maternal Inpatient Data',
    cm09_output_dir: '/data/exports/form-concepts',
    cm10_forms_dir: '/data/schemas/Maternal Inpatient Data',
    cm14_format: 'csv',
    cm14_path: '',
    cm14_output_dir: '/data/exports/drug-reports',
    cm18_folder: '',
    cm18_config_only: false,
    cm18_publish_form: true,
    cm18_auto_allow_decimal: true,
    cm18_encounter_type: '',
    cm18_output_dir: '/data/exports/openmrs3-tabular-import',
    cm18_deploy_spa_ssh: true,
    cm18_deployment_type: 'docker',
    cm18_base_url: '',
    cm18_ssh_host: '',
    cm18_ssh_user: '',
    cm18_ssh_password: '',
    cm18_docker_container: '',
    cm18_spa_dir: '',
    cm19_snapshot_path: '',
    cm19_bundle_path: '',
    cm19_existing_form_policy: 'side_by_side',
    cm19_maternal_encounter_type: '',
    cm19_neonatal_encounter_type: '',
    cm19_output_dir: '/data/exports/openmrs3-careforms-import',
    cm19_base_url: '',
    cm20_forms_path: '',
    cm20_update_mode: 'rules_only',
    cm20_publish_mode: 'preserve',
    cm20_clear_removed_rules: false,
    cm20_target_form_override: '',
    cm20_output_dir: '/data/exports/openmrs3-form-updates',
    cm20_base_url: '',
  });

  const handleInputChange = (field, value) => {
    setInputs((prev) => ({ ...prev, [field]: value }));
  };

  // SSE Job Listener with resilient polling fallback
  useEffect(() => {
    if (!activeJobId) return;

    let pollInterval = null;
    const fetchStatus = async () => {
      try {
        const res = await fetch(`/api/jobs/${activeJobId}`, {
          headers: authHeader(),
        });
        if (res.ok) {
          const data = await res.json();
          if (data) {
            setJobState(data);
            if (data.errors && Array.isArray(data.errors) && data.errors.length > 0) {
              setLiveLogs((prev) => {
                const updated = [...prev];
                data.errors.forEach((err) => {
                  const line = `[ERROR] ${err}`;
                  if (!updated.includes(line)) updated.push(line);
                });
                return updated;
              });
            }
            if (['completed', 'failed', 'cancelled', 'canceled'].includes(data.status)) {
              setIsStreaming(false);
              if (pollInterval) clearInterval(pollInterval);
            }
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

    const token = localStorage.getItem('imnid_token') || localStorage.getItem('token');
    const es = new EventSource(`/api/jobs/${activeJobId}/stream${token ? `?token=${encodeURIComponent(token)}` : ''}`);
    eventSourceRef.current = es;
    setIsStreaming(true);

    const handlePayload = (parsed) => {
      if (!parsed) return;
      if (parsed.type === 'log') {
        const line = typeof parsed.data === 'string'
          ? parsed.data
          : parsed.data?.line || parsed.data?.text || parsed.message || (typeof parsed === 'string' ? parsed : JSON.stringify(parsed.data || parsed));
        if (line) setLiveLogs((prev) => [...prev, line]);
      } else if (parsed.type === 'progress') {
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
          }
        }
      }
    };

    es.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data);
        handlePayload(data);
      } catch (err) {
        if (event.data) setLiveLogs((prev) => [...prev, event.data]);
      }
    };

    es.addEventListener('log', (e) => {
      try {
        const data = JSON.parse(e.data);
        const line = data.line || data.text || (typeof data === 'string' ? data : e.data);
        if (line) setLiveLogs((prev) => [...prev, line]);
      } catch {
        if (e.data) setLiveLogs((prev) => [...prev, e.data]);
      }
    });

    es.addEventListener('progress', (e) => {
      try {
        const data = JSON.parse(e.data);
        if (data) setJobState((prev) => ({ ...(prev || {}), ...data }));
      } catch (err) {
        console.error('Progress event parse error:', err);
      }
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
          }
        }
      } catch (err) {
        console.error('Status event parse error:', err);
      }
    });

    es.onerror = () => {
      // Keep polling fallback active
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

  const collectFolderEntries = async (dirHandle, prefix = '') => {
    const collected = [];
    for await (const entry of dirHandle.values()) {
      const relPath = prefix ? `${prefix}/${entry.name}` : entry.name;
      if (entry.kind === 'file') {
        try {
          const f = await entry.getFile();
          collected.push({ file: f, relPath });
        } catch (err) {
          console.warn('Skipping unreadable file:', relPath, err);
        }
      } else if (entry.kind === 'directory') {
        try {
          const sub = await collectFolderEntries(entry, relPath);
          collected.push(...sub);
        } catch (err) {
          console.warn('Skipping unreadable directory:', relPath, err);
        }
      }
    }
    return collected;
  };

  const handleFolderUpload = async (folderName, fileList, targetField) => {
    if (!fileList || fileList.length === 0) {
      showToast(`No files were found in folder "${folderName || 'selected folder'}".`, 'warning');
      return;
    }
    setUploadingField(targetField);
    const formData = new FormData();
    formData.append('folder_name', folderName || 'uploaded_folder');
    for (const item of fileList) {
      const fileObj = item.file || item;
      const rel = item.relPath || fileObj.webkitRelativePath || fileObj.name;
      formData.append('files', fileObj, rel);
      formData.append('rel_paths', rel);
    }

    try {
      const res = await fetch('/api/concepts/upload-folder', {
        method: 'POST',
        headers: authHeader(),
        body: formData,
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok && data.folder_path) {
        handleInputChange(targetField, data.folder_path);
        showToast(
          `Uploaded folder "${data.folder_name || folderName}" (${data.total_files ?? fileList.length} file(s))`,
          'success'
        );
        if (targetField === 'cm19_bundle_path') {
          await handleScanCm19Bundle(data.folder_path);
        }
      } else {
        showToast(data.detail || 'Folder upload failed', 'error');
      }
    } catch (err) {
      showToast('Folder upload error: ' + err.message, 'error');
    } finally {
      setUploadingField(null);
    }
  };

  const handleBrowseCm19Folder = async () => {
    if (typeof window !== 'undefined' && 'showDirectoryPicker' in window) {
      try {
        const dirHandle = await window.showDirectoryPicker({ mode: 'read' });
        if (dirHandle && dirHandle.name) {
          const files = await collectFolderEntries(dirHandle);
          await handleFolderUpload(dirHandle.name, files, 'cm19_bundle_path');
          return;
        }
      } catch (err) {
        if (err?.name === 'AbortError') return;
        // Fallback to hidden webkitdirectory input when File System Access API is blocked/unavailable
      }
    }
    cm19FolderInputRef.current?.click();
  };

  const handleCm19FolderInputChange = async (e) => {
    const fileList = e.target.files ? Array.from(e.target.files) : [];
    if (fileList.length > 0) {
      const firstRel = fileList[0].webkitRelativePath || '';
      const folderName = firstRel.split('/')[0] || 'careforms_bundle';
      await handleFolderUpload(folderName, fileList, 'cm19_bundle_path');
    }
    e.target.value = '';
  };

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
        if (targetField === 'cm04_file_path') {
          handleFetchPrograms(data.filepath);
        }
        if (targetField === 'cm05_folder_path') {
          handleScanBulkFolder(data.filepath);
        }
        if (targetField === 'cm06_metadata_file') {
          await handleLoadCm06Metadata(data.filepath);
        }
        if (targetField === 'cm08_metadata_file') {
          await handleLoadCm08Metadata(data.filepath);
        }
        if (targetField === 'cm19_bundle_path') {
          await handleScanCm19Bundle(data.filepath);
        }
        if (targetField === 'cm20_forms_path') {
          await handleScanCm20Forms(data.filepath);
        }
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
    setJobState({ status: 'queued', progress: 0 });
    setPreflightResult(null);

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

  const handlePreflightCheck = async () => {
    if (!inputs.cm02_concepts_file) {
      showToast('Please select a concepts JSON file first.', 'warning');
      return;
    }
    setPreflightLoading(true);
    setPreflightResult({ loading: true });
    try {
      const res = await fetch('/api/concepts/check-classes', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...authHeader(),
        },
        body: JSON.stringify({
          concepts_file: inputs.cm02_concepts_file,
          sets_file: inputs.cm02_sets_file || null,
        }),
      });
      const data = await res.json();
      setPreflightResult(data);
      if (data.status === 'ok') {
        showToast('Pre-flight validation passed!', 'success');
      } else if (data.status === 'error') {
        showToast('Pre-flight validation found issues.', 'warning');
      }
    } catch (err) {
      setPreflightResult({ error: err.message });
      showToast(err.message, 'error');
    } finally {
      setPreflightLoading(false);
    }
  };

  const handleSearchConceptSets = async (termOverride) => {
    const term = (termOverride !== undefined ? termOverride : (inputs.cm03_concept_set_name || inputs.cm03_concept_set_uuid || '')).trim();
    if (!term) {
      showToast('Please enter a concept set name to search.', 'warning');
      return;
    }
    setSearchSetLoading(true);
    setSearchSetResults(null);
    try {
      const res = await fetch('/api/concepts/search-sets', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...authHeader(),
        },
        body: JSON.stringify({ term }),
      });
      if (res.ok) {
        const data = await res.json();
        const results = data.results || [];
        setSearchSetResults(results);
        if (results.length === 0) {
          showToast(`No concept sets found matching "${term}".`, 'info');
        } else {
          showToast(`Found ${results.length} concept set(s).`, 'success');
        }
      } else {
        const err = await res.json();
        showToast(err.detail || 'Failed to search concept sets', 'error');
      }
    } catch (err) {
      showToast('Search error: ' + err.message, 'error');
    } finally {
      setSearchSetLoading(false);
    }
  };

  const handleSelectConceptSet = (item) => {
    setSelectedSet(item);
    setInputs((prev) => ({
      ...prev,
      cm03_concept_set_name: item.display,
      cm03_concept_set_uuid: item.uuid,
    }));
  };

  const handleFetchPrograms = async (filePath) => {
    if (!filePath) return;
    setCm04LoadingPrograms(true);
    setCm04Programs([]);
    setInputs((prev) => ({ ...prev, cm04_selected_programs: [] }));
    try {
      const res = await fetch('/api/concepts/extract-programs', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...authHeader(),
        },
        body: JSON.stringify({ file_path: filePath }),
      });
      const data = await res.json();
      if (res.ok) {
        const progs = data.programs || [];
        setCm04Programs(progs);
        const allIds = progs.map((p) => p.id || p.name);
        setInputs((prev) => ({ ...prev, cm04_selected_programs: allIds }));
        if (progs.length > 0) {
          showToast(`Fetched ${progs.length} program(s) from file.`, 'success');
        } else {
          showToast('No programs found in the uploaded file.', 'warning');
        }
      } else {
        showToast(data.detail || 'Failed to inspect programs in file', 'error');
      }
    } catch (err) {
      showToast('Error reading programs: ' + err.message, 'error');
    } finally {
      setCm04LoadingPrograms(false);
    }
  };

  const toggleProgramSelection = (progKey) => {
    setInputs((prev) => {
      const current = prev.cm04_selected_programs || [];
      const updated = current.includes(progKey)
        ? current.filter((id) => id !== progKey)
        : [...current, progKey];
      return { ...prev, cm04_selected_programs: updated };
    });
  };

  const handleSelectAllPrograms = () => {
    const allIds = cm04Programs.map((p) => p.id || p.name);
    setInputs((prev) => ({
      ...prev,
      cm04_selected_programs: prev.cm04_selected_programs?.length === allIds.length ? [] : allIds,
    }));
  };

  const handleScanBulkFolder = async (folderPath, isManual = false) => {
    const path = folderPath || inputs.cm05_folder_path;
    if (!path?.trim()) return;
    setCm05Scanning(true);
    try {
      const res = await fetch('/api/concepts/scan-bulk-folder', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...authHeader(),
        },
        body: JSON.stringify({ folder_path: path.trim() }),
      });
      const data = await res.json();
      if (res.ok) {
        setCm05ScanResult(data);
        if (data.resolved_path && data.resolved_path !== inputs.cm05_folder_path) {
          handleInputChange('cm05_folder_path', data.resolved_path);
        }
      } else {
        setCm05ScanResult(null);
        if (isManual) {
          showToast(data.detail || 'Folder scan failed', 'warning');
        }
      }
    } catch (err) {
      setCm05ScanResult(null);
      if (isManual) {
        showToast('Scan error: ' + err.message, 'error');
      }
    } finally {
      setCm05Scanning(false);
    }
  };

  useEffect(() => {
    if (selectedToolId === 'cm05_bulk_import' && inputs.cm05_folder_path?.trim()) {
      handleScanBulkFolder(inputs.cm05_folder_path, false);
    }
  }, [selectedToolId]);

  const handleLoadCm06Metadata = async (customPath) => {
    const metaPath = (customPath !== undefined ? customPath : inputs.cm06_metadata_file || '').trim();
    if (!metaPath) {
      showToast('Please select or upload a DHIS2 metadata JSON file first.', 'warning');
      return;
    }
    setCm06LoadingPrograms(true);
    try {
      const res = await fetch('/api/concepts/extract-programs', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...authHeader(),
        },
        body: JSON.stringify({ file_path: metaPath }),
      });
      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.detail || 'Failed to inspect DHIS2 metadata JSON.');
      }
      const data = await res.json();
      const progs = data.programs || [];
      setCm06Programs(progs);
      if (progs.length > 0) {
        const currentSelected = progs.find((p) => p.name === inputs.cm06_program_name);
        const selected = currentSelected || progs[0];
        setInputs((prev) => ({
          ...prev,
          cm06_metadata_file: metaPath,
          cm06_program_name: selected.name,
        }));
        setCm06Stages(selected.stages || []);
        showToast(`Loaded ${progs.length} program(s) from metadata.`, 'success');
      } else {
        setInputs((prev) => ({
          ...prev,
          cm06_metadata_file: metaPath,
        }));
        setCm06Stages([]);
        showToast('No programs found in metadata file.', 'warning');
      }
    } catch (e) {
      showToast(e.message || 'Error loading metadata', 'error');
      setCm06Programs([]);
      setCm06Stages([]);
    } finally {
      setCm06LoadingPrograms(false);
    }
  };

  const handleSelectCm06Program = (progName) => {
    handleInputChange('cm06_program_name', progName);
    const prog = cm06Programs.find((p) => p.name === progName);
    if (prog) {
      setCm06Stages(prog.stages || []);
    } else {
      setCm06Stages([]);
    }
  };

  const handleLoadCm08Metadata = async (customPath) => {
    const metaPath = (customPath !== undefined ? customPath : inputs.cm08_metadata_file || '').trim();
    if (!metaPath) {
      showToast('Please select or upload a DHIS2 metadata JSON file first.', 'warning');
      return;
    }
    setCm08LoadingPrograms(true);
    try {
      const res = await fetch('/api/concepts/extract-programs', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...authHeader(),
        },
        body: JSON.stringify({ file_path: metaPath }),
      });
      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.detail || 'Failed to inspect DHIS2 metadata JSON.');
      }
      const data = await res.json();
      const progs = data.programs || [];
      setCm08Programs(progs);
      if (progs.length > 0) {
        const currentSelected = progs.find((p) => p.name === inputs.cm08_program_name);
        const selected = currentSelected || progs[0];
        setInputs((prev) => ({
          ...prev,
          cm08_metadata_file: metaPath,
          cm08_program_name: selected.name,
        }));
        setCm08Stages(selected.stages || []);
        showToast(`Loaded ${progs.length} program(s) from metadata.`, 'success');
      } else {
        setInputs((prev) => ({
          ...prev,
          cm08_metadata_file: metaPath,
        }));
        setCm08Stages([]);
        showToast('No programs found in metadata file.', 'warning');
      }
    } catch (e) {
      showToast(e.message || 'Error loading metadata', 'error');
      setCm08Programs([]);
      setCm08Stages([]);
    } finally {
      setCm08LoadingPrograms(false);
    }
  };

  const handleSelectCm08Program = (progName) => {
    handleInputChange('cm08_program_name', progName);
    const prog = cm08Programs.find((p) => p.name === progName);
    if (prog) {
      setCm08Stages(prog.stages || []);
    } else {
      setCm08Stages([]);
    }
  };

  useEffect(() => {
    if (selectedToolId === 'cm06_gen_schemas' && inputs.cm06_metadata_file && cm06Programs.length === 0) {
      handleLoadCm06Metadata(inputs.cm06_metadata_file);
    }
    if (selectedToolId === 'cm08_enhanced_gen' && inputs.cm08_metadata_file && cm08Programs.length === 0) {
      handleLoadCm08Metadata(inputs.cm08_metadata_file);
    }
  }, [selectedToolId]);

  const handleScanCm19Bundle = async (pathOverride) => {
    const targetPath = (pathOverride ?? inputs.cm19_bundle_path ?? '').trim();
    if (!targetPath) {
      showToast('Please upload a Careforms ZIP or enter the bundle folder path first.', 'warning');
      return;
    }
    setCm19Scanning(true);
    try {
      const res = await fetch('/api/concepts/careforms-scan', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeader() },
        body: JSON.stringify({ bundle_path: targetPath }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setCm19ScanResult(null);
        setCm19PublishForms([]);
        showToast(data.detail || 'Could not scan Careforms bundle.', 'error');
        return;
      }
      setCm19ScanResult(data);
      // Unchecked by default — only explicitly checked forms are published.
      setCm19PublishForms([]);
      showToast(
        `Scanned ${data.forms_count || 0} form(s), ${data.concepts_count || 0} concept(s), ${data.sets_count || 0} ConvSet(s).`,
        'success'
      );
    } catch (err) {
      showToast('Scan error: ' + err.message, 'error');
    } finally {
      setCm19Scanning(false);
    }
  };

  const toggleCm19PublishForm = (formKey) => {
    setCm19PublishForms((prev) =>
      prev.includes(formKey) ? prev.filter((k) => k !== formKey) : [...prev, formKey]
    );
  };

  const handleScanCm20Forms = async (pathOverride) => {
    const targetPath = (pathOverride ?? inputs.cm20_forms_path ?? '').trim();
    if (!targetPath) {
      showToast('Please upload a .json/.zip schema file or enter a folder path first.', 'warning');
      return;
    }
    setCm20Scanning(true);
    try {
      const res = await fetch('/api/concepts/form-update-scan', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeader() },
        body: JSON.stringify({ forms_path: targetPath }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setCm20ScanResult(null);
        showToast(data.detail || 'Could not scan form schema(s).', 'error');
        return;
      }
      setCm20ScanResult(data);
      showToast(`Found ${data.forms_count || 0} valid O3 form schema(s).`, 'success');
    } catch (err) {
      showToast('Scan error: ' + err.message, 'error');
    } finally {
      setCm20Scanning(false);
    }
  };

  const currentTool = TOOLS_3X.find((t) => t.id === selectedToolId) || TOOLS_3X[0];

  const handleRunTool = (isDryRun = false) => {
    const isWrite = ['cm02_import', 'cm05_bulk_import', 'cm10_import_schemas', 'cm14_import_drugs', 'cm18_o3_tabular', 'cm19_o3_careforms', 'cm20_o3_form_update'].includes(selectedToolId);
    if (!isDryRun && isWrite) {
      setShowConfirm(true);
    } else {
      executeActiveTool(isDryRun);
    }
  };

  const executeActiveTool = (isDryRun = false) => {
    setShowConfirm(false);
    if (selectedToolId === 'cm01_bahmni') {
      if (!inputs.cm01_concepts_csv) {
        showToast('Please select or upload a Bahmni Concepts CSV file first.', 'warning');
        return;
      }
      submitJob('/api/concepts/convert-bahmni', {
        concepts_csv: inputs.cm01_concepts_csv,
        sets_csv: inputs.cm01_sets_csv || null,
        output_dir: inputs.cm01_output_dir || null,
      });
    } else if (selectedToolId === 'cm02_import') {
      if (!inputs.cm02_concepts_file) {
        showToast('Please select or upload an OpenMRS Concepts JSON file first.', 'warning');
        return;
      }
      submitJob('/api/concepts/import', {
        concepts_file: inputs.cm02_concepts_file,
        sets_file: inputs.cm02_sets_file || null,
        dry_run: isDryRun,
        output_dir: inputs.cm02_output_dir || null,
      });
    } else if (selectedToolId === 'cm03_export_set') {
      const target = (inputs.cm03_concept_set_name || inputs.cm03_concept_set_uuid || '').trim();
      if (!target) {
        showToast('Please enter or search for a Concept Set Name or UUID to export.', 'warning');
        return;
      }
      submitJob('/api/concepts/export-set', {
        concept_set_name: inputs.cm03_concept_set_name?.trim() || null,
        concept_set_uuid: inputs.cm03_concept_set_uuid?.trim() || null,
        root_uuid: target,
        output_dir: inputs.cm03_output_dir || null,
        dry_run: isDryRun,
      });
    } else if (selectedToolId === 'cm04_dhis2_conv') {
      if (!inputs.cm04_file_path?.trim()) {
        showToast(
          inputs.cm04_source_type === 'dictionary'
            ? 'Please select or upload a Data Dictionary CSV/Excel file first.'
            : 'Please select or upload a DHIS2 Metadata JSON file first.',
          'warning'
        );
        return;
      }
      if (!inputs.cm04_selected_programs || inputs.cm04_selected_programs.length === 0) {
        showToast('Please select at least one program to convert.', 'warning');
        return;
      }
      submitJob('/api/concepts/convert-dhis2', {
        source_type: inputs.cm04_source_type || 'json',
        file_path: inputs.cm04_file_path.trim(),
        selected_program_ids: inputs.cm04_selected_programs,
        output_dir: inputs.cm04_output_dir || null,
        dry_run: isDryRun,
      });
    } else if (selectedToolId === 'cm05_bulk_import') {
      if (!inputs.cm05_folder_path?.trim()) {
        showToast('Please select a program directory containing concept JSON files.', 'warning');
        return;
      }
      submitJob('/api/concepts/bulk-import', {
        folder_path: inputs.cm05_folder_path.trim(),
        dry_run: isDryRun,
        output_dir: inputs.cm05_output_dir || null,
      });
    } else if (selectedToolId === 'cm06_gen_schemas') {
      if (!inputs.cm06_metadata_file?.trim()) {
        showToast('Please select or upload a DHIS2 Metadata JSON file.', 'warning');
        return;
      }
      if (!inputs.cm06_concepts_file?.trim()) {
        showToast('Please select or upload an OpenMRS Concepts CSV file.', 'warning');
        return;
      }
      if (!inputs.cm06_output_dir?.trim()) {
        showToast('Please specify an output directory.', 'warning');
        return;
      }
      if (!inputs.cm06_program_name?.trim()) {
        showToast('Please select or enter a program name.', 'warning');
        return;
      }
      if (cm06Stages && cm06Stages.length === 0 && cm06Programs.length > 0) {
        showToast('Selected program has no stages.', 'warning');
        return;
      }
      submitJob('/api/concepts/generate-schemas', {
        program_name: inputs.cm06_program_name.trim(),
        metadata_file: inputs.cm06_metadata_file.trim(),
        concepts_file: inputs.cm06_concepts_file.trim(),
        encounter_type: (inputs.cm06_encounter_type || '').trim(),
        data_dictionary_path: inputs.cm06_use_dictionary && inputs.cm06_data_dictionary?.trim() ? inputs.cm06_data_dictionary.trim() : null,
        output_dir: inputs.cm06_output_dir?.trim() || null,
        dry_run: isDryRun,
      });
    } else if (selectedToolId === 'cm07_export_all') {
      const chosenFmt = (inputs.cm07_format || 'csv').trim().toLowerCase();
      const defaultFilename = `openmrs_all_concepts.${chosenFmt}`;
      const chosenFilename = (inputs.cm07_output_filename || defaultFilename).trim();
      submitJob('/api/concepts/export-all', {
        format: chosenFmt,
        export_format: chosenFmt,
        output_dir: inputs.cm07_output_dir?.trim() || null,
        output_filename: chosenFilename,
        dry_run: isDryRun,
      });
    } else if (selectedToolId === 'cm08_enhanced_gen') {
      if (!inputs.cm08_metadata_file?.trim()) {
        showToast('Please select or upload a DHIS2 Metadata JSON file.', 'warning');
        return;
      }
      if (!inputs.cm08_concepts_file?.trim()) {
        showToast('Please select or upload an OpenMRS Concepts CSV file.', 'warning');
        return;
      }
      if (!inputs.cm08_program_name?.trim()) {
        showToast('Please select or specify a program name.', 'warning');
        return;
      }
      submitJob('/api/concepts/enhanced-generator', {
        program_name: inputs.cm08_program_name.trim(),
        metadata_file: inputs.cm08_metadata_file.trim(),
        concepts_file: inputs.cm08_concepts_file.trim(),
        encounter_type: (inputs.cm08_encounter_type || '').trim(),
        data_dictionary_path: inputs.cm08_use_dictionary && inputs.cm08_data_dictionary?.trim() ? inputs.cm08_data_dictionary.trim() : null,
        output_dir: inputs.cm08_output_dir?.trim() || null,
        dry_run: isDryRun,
      });

    } else if (selectedToolId === 'cm09_export_form_concepts') {
      if (!inputs.cm09_forms_dir?.trim()) {
        showToast('Please select the directory containing form schemas.', 'warning');
        return;
      }
      submitJob('/api/concepts/export-form-concepts', {
        forms_dir: inputs.cm09_forms_dir.trim(),
        output_dir: inputs.cm09_output_dir || null,
        dry_run: isDryRun,
      });
    } else if (selectedToolId === 'cm10_import_schemas') {
      if (!inputs.cm10_forms_dir?.trim()) {
        showToast('Please select the forms directory or file.', 'warning');
        return;
      }
      submitJob('/api/concepts/import-schemas', {
        forms_dir: inputs.cm10_forms_dir.trim(),
        dry_run: isDryRun,
      });
    } else if (selectedToolId === 'cm14_import_drugs') {
      if (!inputs.cm14_path?.trim()) {
        showToast(
          `Please select or upload a ${inputs.cm14_format === 'json' ? 'JSON' : 'CSV'} file containing drug formulations.`,
          'warning'
        );
        return;
      }
      submitJob('/api/concepts/import-drugs', {
        path: inputs.cm14_path.trim(),
        file_format: inputs.cm14_format || 'csv',
        output_dir: inputs.cm14_output_dir?.trim() || null,
        dry_run: isDryRun,
      });
    } else if (selectedToolId === 'cm18_o3_tabular') {
      if (!inputs.cm18_folder?.trim()) {
        showToast('Please upload or select a tabular ZIP archive or folder (e.g. LCG_openmrs3_import.zip).', 'warning');
        return;
      }
      submitJob('/api/concepts/openmrs3-tabular-import', {
        folder: inputs.cm18_folder.trim(),
        apply: !isDryRun,
        config_only: Boolean(inputs.cm18_config_only),
        publish_form: Boolean(inputs.cm18_publish_form),
        auto_allow_decimal: Boolean(inputs.cm18_auto_allow_decimal),
        encounter_type: inputs.cm18_encounter_type?.trim() || null,
        base_url: inputs.cm18_base_url?.trim() || null,
        output_dir: inputs.cm18_output_dir?.trim() || null,
        deploy_spa_ssh: Boolean(inputs.cm18_deploy_spa_ssh),
        deployment_type: inputs.cm18_deployment_type || 'docker',
        ssh_host: inputs.cm18_ssh_host?.trim() || null,
        ssh_user: inputs.cm18_ssh_user?.trim() || null,
        ssh_password: inputs.cm18_ssh_password || null,
        docker_container: inputs.cm18_docker_container?.trim() || null,
        spa_dir: inputs.cm18_spa_dir?.trim() || null,
      });
    } else if (selectedToolId === 'cm19_o3_careforms') {
      if (!inputs.cm19_snapshot_path?.trim()) {
        showToast('Please upload or enter the CM-07 server concept snapshot (.json recommended or .csv).', 'warning');
        return;
      }
      if (!inputs.cm19_bundle_path?.trim()) {
        showToast('Please upload a Careforms ZIP or enter the bundle folder path.', 'warning');
        return;
      }
      submitJob('/api/concepts/careforms-import', {
        bundle_path: inputs.cm19_bundle_path.trim(),
        snapshot_path: inputs.cm19_snapshot_path.trim(),
        apply: !isDryRun,
        existing_form_policy: inputs.cm19_existing_form_policy || 'side_by_side',
        publish_forms: cm19PublishForms,
        maternal_encounter_type: inputs.cm19_maternal_encounter_type?.trim() || null,
        neonatal_encounter_type: inputs.cm19_neonatal_encounter_type?.trim() || null,
        base_url: inputs.cm19_base_url?.trim() || null,
        output_dir: inputs.cm19_output_dir?.trim() || null,
      });
    } else if (selectedToolId === 'cm20_o3_form_update') {
      if (!inputs.cm20_forms_path?.trim()) {
        showToast('Please upload an updated .json/.zip form schema or enter its path.', 'warning');
        return;
      }
      submitJob('/api/concepts/form-update', {
        forms_path: inputs.cm20_forms_path.trim(),
        update_mode: inputs.cm20_update_mode || 'rules_only',
        publish_mode: inputs.cm20_publish_mode || 'preserve',
        clear_removed_rules: Boolean(inputs.cm20_clear_removed_rules),
        target_form_override: inputs.cm20_target_form_override?.trim() || null,
        apply: !isDryRun,
        base_url: inputs.cm20_base_url?.trim() || null,
        output_dir: inputs.cm20_output_dir?.trim() || null,
      });
    }
  };

  const renderSchemaDictionaryAndOverrides = (prefix, { placeholder, outputHint, overrideHint }) => {
    const dictField = `${prefix}_data_dictionary`;
    const useDictField = `${prefix}_use_dictionary`;
    const outputField = `${prefix}_output_dir`;
    const encField = `${prefix}_encounter_type`;
    return (
      <>
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 items-start">
          <div className="space-y-2">
            <OptionCard
              id={`${prefix}-use-dictionary`}
            title="Use DHIS2 Data Dictionary (.xlsx)"
            description="Match against DHIS2 data element UIDs & codes; uncheck to match using Concepts CSV names only"
            checked={Boolean(inputs[useDictField])}
            onChange={(e) => handleInputChange(useDictField, e.target.checked)}
            footer={
              inputs[useDictField] ? (
                <div className="space-y-1.5 pt-1">
                  <div className="flex flex-col sm:flex-row gap-2">
                    <input
                      type="text"
                      value={inputs[dictField]}
                      onChange={(e) => handleInputChange(dictField, e.target.value)}
                      placeholder={placeholder}
                      className="flex-1 text-xs px-3 py-2 rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-900 dark:text-slate-100 font-mono"
                    />
                    <label className={`inline-flex items-center justify-center px-3 py-2 text-xs font-medium rounded-md border border-slate-300 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800 cursor-pointer text-slate-700 dark:text-slate-300 shrink-0 ${uploadingField === dictField ? 'opacity-60 cursor-wait' : ''}`}>
                      {uploadingField === dictField ? (
                        <span className="flex items-center gap-1.5">
                          <RefreshCw className="w-3.5 h-3.5 animate-spin text-teal-600" />
                          Uploading...
                        </span>
                      ) : (
                        'Browse...'
                      )}
                      <input
                        type="file"
                        accept=".xlsx,.xls"
                        className="hidden"
                        disabled={uploadingField === dictField}
                        onClick={(e) => { e.target.value = null; }}
                        onChange={(e) => {
                          if (e.target.files?.[0]) {
                            handleFileUpload(e.target.files[0], dictField);
                          }
                        }}
                      />
                    </label>
                  </div>
                  <div className="flex items-center gap-1.5 text-[11px] text-slate-500">
                    <span>Server Quick Pick:</span>
                    <button
                      type="button"
                      onClick={() => handleInputChange(dictField, '/data/uploads/NCF_DD.xlsx')}
                      className="font-mono text-teal-600 dark:text-teal-400 hover:underline"
                    >
                      /data/uploads/NCF_DD.xlsx
                    </button>
                  </div>
                </div>
              ) : null
            }
            />
          </div>

          <DirectoryPicker
            label="Output Directory"
            tooltip="Folder where generated OpenMRS 3.x form schema JSON files will be saved."
            value={inputs[outputField]}
            onChange={(val) => handleInputChange(outputField, val)}
            helperText={outputHint}
          />
        </div>
        <AdvancedOptionsPanel
          title="Schema Overrides"
          hint={overrideHint}
          isModified={Boolean(inputs[encField])}
          summaryChips={[
            { label: 'Encounter Type', value: inputs[encField] ? 'Custom UUID' : 'Auto', modified: Boolean(inputs[encField]) },
          ]}
          onReset={() => handleInputChange(encField, '')}
        >
          <TextInput
            label="Encounter Type UUID"
            tooltip="Optional OpenMRS Encounter Type UUID assigned to generated form schemas."
            value={inputs[encField]}
            onChange={(e) => handleInputChange(encField, e.target.value)}
            placeholder="e.g. e22e39fd-7db2-45e7-80f1-60fa0d7a4378"
            helperText="Optional OpenMRS encounter type UUID to include in generated form schemas"
          />
        </AdvancedOptionsPanel>
      </>
    );
  };

  return (
    <div className="space-y-6 w-full">
      <PageHeader
        hero
        accent="violet"
        icon={<Layers className="w-5 h-5" />}
        title="OpenMRS 3.x Tools"
        subtitle="Convert concepts, generate O3 form schemas with skip logic, and bulk import metadata bundles."
        breadcrumbs={[
          { label: 'Overview', to: '/' },
          { label: 'Concepts & Forms', to: '/concepts' },
          { label: 'OpenMRS 3.x Tools' },
        ]}
      />

      {/* Top Tool Selector — spacious grid showing full readable tool names */}
      <div className="bg-white dark:bg-[#0e1525] rounded-2xl border border-slate-200/80 dark:border-slate-800/90 p-4 sm:p-5 shadow-card">
        <div className="flex items-center justify-between gap-2 mb-3.5">
          <span className="text-xs font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">
            Select OpenMRS 3.x Utility ({TOOLS_3X.length} Tools)
          </span>
          <span className="text-xs font-semibold text-violet-700 dark:text-violet-300 bg-violet-50 dark:bg-violet-950/50 border border-violet-200/80 dark:border-violet-800/60 px-2.5 py-0.5 rounded-full">
            Active: {currentTool.code}
          </span>
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-3">
          {TOOLS_3X.map((tool) => {
            const isSelected = selectedToolId === tool.id;
            const ToolIcon = tool.icon || Layers;
            return (
              <button
                key={tool.id}
                type="button"
                aria-pressed={isSelected}
                onClick={() => setSelectedToolId(tool.id)}
                title={`${tool.code} · ${tool.name}`}
                className={`group p-3.5 rounded-xl text-left transition-all duration-150 flex flex-col gap-2 border w-full cursor-pointer ${
                  isSelected
                    ? 'bg-gradient-to-br from-violet-50/90 to-indigo-50/50 dark:from-violet-950/60 dark:to-indigo-950/30 border-violet-500 dark:border-violet-400 text-violet-950 dark:text-violet-50 shadow-card ring-2 ring-violet-500/20'
                    : 'border-slate-200/85 dark:border-slate-800 hover:border-violet-300 dark:hover:border-violet-700/80 bg-slate-50/50 dark:bg-slate-900/50 text-slate-800 dark:text-slate-200 hover:bg-white dark:hover:bg-slate-900 hover:shadow-sm hover:-translate-y-0.5'
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <div
                      className={`w-7 h-7 rounded-lg flex items-center justify-center border shrink-0 transition-colors ${
                        isSelected
                          ? 'bg-gradient-to-b from-violet-500 to-violet-600 text-white border-violet-600 shadow-xs'
                          : 'bg-white dark:bg-slate-800 text-slate-600 dark:text-slate-300 border-slate-200/90 dark:border-slate-700 group-hover:text-violet-600 dark:group-hover:text-violet-400'
                      }`}
                    >
                      <ToolIcon className="w-3.5 h-3.5" />
                    </div>
                    <span
                      className={`font-mono text-xs font-bold tracking-wide px-2 py-0.5 rounded-md border ${
                        isSelected
                          ? 'bg-violet-600 text-white border-violet-600 dark:bg-violet-500 dark:border-violet-400'
                          : 'bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-300 border-slate-200/80 dark:border-slate-700'
                      }`}
                    >
                      {tool.code}
                    </span>
                  </div>
                  {isSelected && (
                    <span className="w-2 h-2 rounded-full bg-violet-500 dark:bg-violet-400 shrink-0" />
                  )}
                </div>
                <div className="font-bold text-[13px] leading-snug text-slate-900 dark:text-white">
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
            <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 w-full">
              <div className="flex items-center gap-2">
                <span className="font-sans text-xs font-bold text-teal-600 dark:text-teal-400 px-2 py-0.5 rounded bg-teal-50 dark:bg-teal-950/40 border border-teal-200/60 dark:border-teal-800/60">
                  {currentTool.code}
                </span>
                <CardTitle>{currentTool.name}</CardTitle>
              </div>

              {/* Action Buttons visible right at top */}
              <div className="flex items-center gap-2 flex-wrap">
                {selectedToolId !== 'cm01_bahmni' && (
                  <Button
                    variant="secondary"
                    size="sm"
                    icon={<RotateCcw className="w-3.5 h-3.5 text-amber-500" />}
                    loading={isStreaming}
                    disabled={isViewer}
                    onClick={() => handleRunTool(true)}
                  >
                    Dry-Run
                  </Button>
                )}
                <Button
                  variant="primary"
                  size="sm"
                  icon={<Play className="w-3.5 h-3.5" />}
                  loading={isStreaming}
                  disabled={isViewer}
                  onClick={() => handleRunTool(false)}
                >
                  Execute
                </Button>
              </div>
            </div>
          </CardHeader>
          <CardContent className="space-y-3">
            {/* CM-01: Bahmni Concept Converter */}
            {selectedToolId === 'cm01_bahmni' && (
              <div className="space-y-4">
                <div className="grid grid-cols-1 md:grid-cols-3 gap-4 items-start">
                  <div className="space-y-1">
                    <FieldLabel
                      htmlFor="cm01_concepts_csv_input"
                      label="Concepts CSV"
                      required
                      tooltip="Exported Bahmni concepts CSV file (for example, concepts.csv) to convert to OpenMRS 3.x format."
                    />
                    <FileDropzone
                      id="cm01_concepts_csv_input"
                      accept=".csv"
                      filePath={inputs.cm01_concepts_csv}
                      uploading={uploadingField === 'cm01_concepts_csv'}
                      onFileSelect={(selectedFile) => handleFileUpload(selectedFile, 'cm01_concepts_csv')}
                      onRemove={() => handleInputChange('cm01_concepts_csv', '')}
                      helperText="Drag & drop Bahmni Concepts CSV file"
                    />
                  </div>
                  <div className="space-y-1">
                    <FieldLabel
                      htmlFor="cm01_sets_csv_input"
                      label="Concept Sets CSV"
                      tooltip="Optional Bahmni concept_sets.csv file describing parent-child concept groupings."
                    />
                    <FileDropzone
                      id="cm01_sets_csv_input"
                      accept=".csv"
                      filePath={inputs.cm01_sets_csv}
                      uploading={uploadingField === 'cm01_sets_csv'}
                      onFileSelect={(selectedFile) => handleFileUpload(selectedFile, 'cm01_sets_csv')}
                      onRemove={() => handleInputChange('cm01_sets_csv', '')}
                      helperText="Optional Bahmni Concept Sets CSV file"
                    />
                  </div>
                  <DirectoryPicker
                    label="Output Directory"
                    tooltip="Folder where the converted OpenMRS 3.x JSON files and ZIP bundle will be saved."
                    value={inputs.cm01_output_dir}
                    onChange={(val) => handleInputChange('cm01_output_dir', val)}
                    helperText="Select or browse the target directory where the converted JSON files and zip bundle will be saved"
                  />
                </div>
              </div>
            )}

            {/* CM-02: Import Concepts & Sets */}
            {selectedToolId === 'cm02_import' && (
              <div className="space-y-4">
                <div className="flex items-center gap-2 p-2.5 rounded-lg bg-emerald-500/10 border border-emerald-500/20 text-xs text-emerald-400">
                  <Server className="w-4 h-4 text-emerald-400 shrink-0" />
                  <span>Using saved <strong>OpenMRS 3.x</strong> connection credentials from Settings & Connections.</span>
                </div>
                <div className="grid grid-cols-1 md:grid-cols-3 gap-4 items-start">
                  <div className="space-y-1">
                    <FieldLabel
                      htmlFor="cm02_concepts_file_input"
                      label="Concepts JSON"
                      required
                      tooltip="OpenMRS 3.x concepts JSON file to import into the server."
                    />
                    <FileDropzone
                      id="cm02_concepts_file_input"
                      accept=".json"
                      filePath={inputs.cm02_concepts_file}
                      uploading={uploadingField === 'cm02_concepts_file'}
                      onFileSelect={(selectedFile) => handleFileUpload(selectedFile, 'cm02_concepts_file')}
                      onRemove={() => handleInputChange('cm02_concepts_file', '')}
                      helperText="Drag & drop OpenMRS 3 Concepts JSON file"
                    />
                  </div>
                  <div className="space-y-1">
                    <FieldLabel
                      htmlFor="cm02_sets_file_input"
                      label="Concept Sets JSON"
                      tooltip="Optional JSON file defining concept set groupings to import after concepts."
                    />
                    <FileDropzone
                      id="cm02_sets_file_input"
                      accept=".json"
                      filePath={inputs.cm02_sets_file}
                      uploading={uploadingField === 'cm02_sets_file'}
                      onFileSelect={(selectedFile) => handleFileUpload(selectedFile, 'cm02_sets_file')}
                      onRemove={() => handleInputChange('cm02_sets_file', '')}
                      helperText="Optional Concept Sets JSON file"
                    />
                  </div>
                  <DirectoryPicker
                    label="Report Directory"
                    tooltip="Folder where the CSV import audit report will be saved."
                    value={inputs.cm02_output_dir}
                    onChange={(val) => handleInputChange('cm02_output_dir', val)}
                    helperText="Select or browse the target directory where the import CSV report will be saved"
                  />
                </div>
                <div className="flex items-center justify-center pt-1">
                  <Button
                    variant="secondary"
                    size="sm"
                    loading={preflightLoading}
                    onClick={handlePreflightCheck}
                  >
                    Pre-flight Check Classes
                  </Button>
                </div>
                {preflightResult && (
                  <div className="p-3 bg-slate-50 dark:bg-slate-850 rounded-lg border border-slate-200 dark:border-slate-800 text-xs">
                    {preflightResult.error ? (
                      <p className="text-rose-500 font-semibold">{preflightResult.error}</p>
                    ) : (
                      <div className="space-y-1">
                        <p className="font-semibold text-teal-700 dark:text-teal-400">Pre-flight Validation Result:</p>
                        <p>Classes Checked: {preflightResult.classes_checked || 'OK'}</p>
                        {preflightResult.missing_classes?.length > 0 && (
                          <p className="text-amber-600">Missing Classes: {preflightResult.missing_classes.join(', ')}</p>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}

            {/* CM-03: Export Concept Set */}
            {selectedToolId === 'cm03_export_set' && (
              <div className="space-y-4">
                <div className="flex items-center gap-2 p-2.5 rounded-lg bg-emerald-500/10 border border-emerald-500/20 text-xs text-emerald-400">
                  <Server className="w-4 h-4 text-emerald-400 shrink-0" />
                  <span>Using saved <strong>OpenMRS 3.x</strong> connection credentials from Settings & Connections.</span>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-start">
                  <div className="space-y-1.5">
                    <FieldLabel
                      htmlFor="cm03_concept_set_input"
                      label="Concept Set"
                      required
                      tooltip="Type a concept set name and click Search OpenMRS to look up matching sets on your live server, or enter the name/UUID directly."
                    />
                    <div className="flex items-center gap-2">
                      <div className="flex-1">
                        <TextInput
                          id="cm03_concept_set_input"
                          value={inputs.cm03_concept_set_name || inputs.cm03_concept_set_uuid || ''}
                          onChange={(e) => {
                            const val = e.target.value;
                            handleInputChange('cm03_concept_set_name', val);
                            handleInputChange('cm03_concept_set_uuid', val);
                            setSelectedSet(null);
                          }}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter') {
                              e.preventDefault();
                              handleSearchConceptSets();
                            }
                          }}
                          placeholder="Search by name (e.g. Heparins, Antenatal Care) or enter UUID..."
                        />
                      </div>
                      <Button
                        type="button"
                        variant="secondary"
                        size="md"
                        onClick={() => handleSearchConceptSets()}
                        loading={searchSetLoading}
                        icon={<Search className="w-4 h-4" />}
                        className="shrink-0"
                      >
                        Search OpenMRS
                      </Button>
                    </div>
                  </div>
                  <DirectoryPicker
                    label="Output Directory"
                    tooltip="Folder where the exported JSON files and ZIP bundle will be saved."
                    value={inputs.cm03_output_dir}
                    onChange={(val) => handleInputChange('cm03_output_dir', val)}
                    helperText="Select or browse the target directory where the exported JSON files and zip bundle will be saved"
                  />
                </div>

                {/* Search Results Display */}
                {searchSetResults && (
                  <div className="p-3 bg-slate-50 dark:bg-slate-850 rounded-lg border border-slate-200 dark:border-slate-800 space-y-2 text-xs">
                    <div className="flex items-center justify-between text-slate-600 dark:text-slate-400">
                      <span className="font-semibold text-slate-700 dark:text-slate-300">
                        Matching Concept Sets ({searchSetResults.length}):
                      </span>
                      {searchSetResults.length > 0 && (
                        <span>Click a concept set to select it for export</span>
                      )}
                    </div>

                    {searchSetResults.length === 0 ? (
                      <p className="text-slate-500 italic py-2">
                        No concept sets found matching your search term. Try a different keyword.
                      </p>
                    ) : (
                      <div className="grid grid-cols-1 gap-2 max-h-56 overflow-y-auto pr-1">
                        {searchSetResults.map((item) => {
                          const isSelected = (inputs.cm03_concept_set_uuid === item.uuid) || (selectedSet?.uuid === item.uuid);
                          return (
                            <button
                              key={item.uuid}
                              type="button"
                              onClick={() => handleSelectConceptSet(item)}
                              className={`text-left p-2.5 rounded-md border transition-all flex items-center justify-between gap-3 ${
                                isSelected
                                  ? 'bg-teal-50 dark:bg-teal-950/40 border-teal-500 text-teal-950 dark:text-teal-200 ring-1 ring-teal-500'
                                  : 'bg-white dark:bg-slate-900 border-slate-200 dark:border-slate-800 hover:border-teal-400'
                              }`}
                            >
                              <div className="min-w-0 flex-1">
                                <div className="flex items-center gap-2">
                                  <span className="font-semibold text-sm text-slate-900 dark:text-white truncate">
                                    {item.display}
                                  </span>
                                  {item.concept_class && (
                                    <span className="text-[10px] uppercase font-bold tracking-wider px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400">
                                      {item.concept_class}
                                    </span>
                                  )}
                                  {item.members_count !== undefined && (
                                    <span className="text-[10px] px-1.5 py-0.5 rounded bg-teal-100 dark:bg-teal-900/50 text-teal-700 dark:text-teal-300 font-medium">
                                      {item.members_count} members
                                    </span>
                                  )}
                                </div>
                                <p className="text-[11px] font-mono text-slate-500 dark:text-slate-400 truncate mt-0.5">
                                  UUID: {item.uuid}
                                </p>
                              </div>
                              {isSelected ? (
                                <span className="flex items-center gap-1 text-xs font-semibold text-teal-600 dark:text-teal-400 shrink-0">
                                  <CheckCircle2 className="w-4 h-4 text-teal-500" />
                                  Selected
                                </span>
                              ) : (
                                <span className="text-xs text-slate-400 hover:text-teal-600 dark:hover:text-teal-400 shrink-0 font-medium">
                                  Select &rarr;
                                </span>
                              )}
                            </button>
                          );
                        })}
                      </div>
                    )}
                  </div>
                )}

                {/* Selected Set Details Badge */}
                {selectedSet && (
                  <div className="p-2.5 rounded-lg bg-teal-500/10 border border-teal-500/20 text-xs text-teal-700 dark:text-teal-300 flex items-center justify-between">
                    <div>
                      <span className="font-semibold">Selected Concept Set: </span>
                      <span>{selectedSet.display}</span>
                      <span className="font-mono text-[11px] text-teal-600 dark:text-teal-400 ml-2">
                        ({selectedSet.uuid})
                      </span>
                    </div>
                    {selectedSet.members_count !== undefined && (
                      <span className="font-medium text-xs">
                        {selectedSet.members_count} direct members
                      </span>
                    )}
                  </div>
                )}

              </div>
            )}

            {/* CM-04: DHIS2 Metadata / Data Dictionary Converter */}
            {selectedToolId === 'cm04_dhis2_conv' && (
              <div className="space-y-4">
                {/* 1. Source Option Choice: Metadata JSON vs Data Dictionary CSV */}
                <div>
                  <FieldLabel
                    label="Conversion Source"
                    required
                    tooltip="Choose whether to convert from a DHIS2 Metadata JSON export or a Data Dictionary spreadsheet."
                  />
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <button
                      type="button"
                      onClick={() => {
                        handleInputChange('cm04_source_type', 'json');
                        handleInputChange('cm04_file_path', '');
                        setCm04Programs([]);
                        setInputs((prev) => ({ ...prev, cm04_selected_programs: [] }));
                      }}
                      className={`p-3 rounded-lg border text-left transition-all flex items-start gap-3 cursor-pointer ${
                        (inputs.cm04_source_type || 'json') === 'json'
                          ? 'bg-teal-50/70 dark:bg-teal-950/40 border-teal-500 ring-1 ring-teal-500 text-teal-950 dark:text-teal-200'
                          : 'bg-white dark:bg-slate-900 border-slate-200 dark:border-slate-800 hover:border-slate-300 dark:hover:border-slate-700'
                      }`}
                    >
                      <div className={`p-2 rounded-md shrink-0 ${
                        (inputs.cm04_source_type || 'json') === 'json' ? 'bg-teal-500 text-white' : 'bg-slate-100 dark:bg-slate-800 text-slate-500'
                      }`}>
                        <FileText className="w-5 h-5" />
                      </div>
                      <div>
                        <div className="font-semibold text-xs text-slate-900 dark:text-slate-100">
                          DHIS2 Metadata JSON File
                        </div>
                        <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
                          Full DHIS2 tracker export (.json) containing programs, stages, sections, and data elements
                        </p>
                      </div>
                    </button>

                    <button
                      type="button"
                      onClick={() => {
                        handleInputChange('cm04_source_type', 'dictionary');
                        handleInputChange('cm04_file_path', '');
                        setCm04Programs([]);
                        setInputs((prev) => ({ ...prev, cm04_selected_programs: [] }));
                      }}
                      className={`p-3 rounded-lg border text-left transition-all flex items-start gap-3 cursor-pointer ${
                        inputs.cm04_source_type === 'dictionary'
                          ? 'bg-teal-50/70 dark:bg-teal-950/40 border-teal-500 ring-1 ring-teal-500 text-teal-950 dark:text-teal-200'
                          : 'bg-white dark:bg-slate-900 border-slate-200 dark:border-slate-800 hover:border-slate-300 dark:hover:border-slate-700'
                      }`}
                    >
                      <div className={`p-2 rounded-md shrink-0 ${
                        inputs.cm04_source_type === 'dictionary' ? 'bg-teal-500 text-white' : 'bg-slate-100 dark:bg-slate-800 text-slate-500'
                      }`}>
                        <FileSpreadsheet className="w-5 h-5" />
                      </div>
                      <div>
                        <div className="font-semibold text-xs text-slate-900 dark:text-slate-100">
                          Data Dictionary CSV / Excel File
                        </div>
                        <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
                          Data dictionary export (.csv, .xlsx) with Stage Name, Section Name, and Data Elements
                        </p>
                      </div>
                    </button>
                  </div>
                </div>

                {/* 2. Single File Upload / Browse Input + Output Destination */}
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-start">
                  <div className="p-3 bg-slate-50 dark:bg-slate-850 rounded-lg border border-slate-200 dark:border-slate-800 space-y-2">
                    <FieldLabel
                      htmlFor="cm04_file_upload"
                      label={inputs.cm04_source_type === 'dictionary' ? 'Data Dictionary File' : 'Metadata JSON File'}
                      required
                      tooltip={
                        inputs.cm04_source_type === 'dictionary'
                          ? 'Spreadsheet (.csv, .xlsx) containing Data Dictionary elements and options.'
                          : 'DHIS2 Metadata JSON export file containing programs, data elements, and option sets.'
                      }
                    />
                    <FileDropzone
                      id="cm04_file_upload"
                      accept={inputs.cm04_source_type === 'dictionary' ? '.csv,.xlsx,.xls,.tsv' : '.json'}
                      filePath={inputs.cm04_file_path}
                      uploading={uploadingField === 'cm04_file_path'}
                      onFileSelect={(selectedFile) => handleFileUpload(selectedFile, 'cm04_file_path')}
                      onRemove={() => {
                        handleInputChange('cm04_file_path', '');
                        setCm04Programs([]);
                      }}
                      helperText={inputs.cm04_source_type === 'dictionary' ? 'Data dictionary spreadsheet (.csv, .xlsx)' : 'DHIS2 metadata export (.json)'}
                    />
                    {inputs.cm04_file_path && !cm04LoadingPrograms && (
                      <div className="pt-1">
                        <Button
                          type="button"
                          size="xs"
                          variant="secondary"
                          onClick={() => handleFetchPrograms(inputs.cm04_file_path)}
                          loading={cm04LoadingPrograms}
                          className="shrink-0"
                        >
                          Re-scan Programs
                        </Button>
                      </div>
                    )}
                  </div>
                  <DirectoryPicker
                    label="Output Directory"
                    tooltip="Folder where converted program concept folders and the ZIP archive will be saved."
                    value={inputs.cm04_output_dir}
                    onChange={(val) => handleInputChange('cm04_output_dir', val)}
                    helperText="Select or browse the target directory where the converted program concept folders and zip archive will be saved"
                  />
                </div>

                {/* Loading indicator while inspecting */}
                {cm04LoadingPrograms && (
                  <div className="p-4 rounded-lg bg-teal-50 dark:bg-teal-950/30 border border-teal-200 dark:border-teal-800/40 text-center space-y-2">
                    <div className="animate-spin inline-block w-5 h-5 border-2 border-teal-500 border-t-transparent rounded-full" />
                    <p className="text-xs text-teal-700 dark:text-teal-300 font-medium">
                      Inspecting file and fetching available programs...
                    </p>
                  </div>
                )}

                {/* 3. Program Selection Checklist */}
                {!cm04LoadingPrograms && cm04Programs && cm04Programs.length > 0 && (
                  <div className="p-3.5 bg-white dark:bg-slate-900 rounded-lg border border-slate-200 dark:border-slate-800 space-y-3">
                    <div className="flex items-center justify-between flex-wrap gap-2 pb-2 border-b border-slate-100 dark:border-slate-800">
                      <div>
                        <span className="font-semibold text-xs text-slate-900 dark:text-white">
                          Available Programs in File ({cm04Programs.length}):
                        </span>
                        <span className="ml-2 text-[11px] text-teal-600 dark:text-teal-400 font-medium">
                          ({inputs.cm04_selected_programs?.length || 0} selected)
                        </span>
                      </div>
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={handleSelectAllPrograms}
                          className="text-xs font-semibold text-teal-600 dark:text-teal-400 hover:underline cursor-pointer"
                        >
                          {inputs.cm04_selected_programs?.length === cm04Programs.length
                            ? 'Deselect All'
                            : 'Select All'}
                        </button>
                      </div>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 max-h-60 overflow-y-auto pr-1">
                      {cm04Programs.map((prog) => {
                        const progKey = prog.id || prog.name;
                        const isChecked = (inputs.cm04_selected_programs || []).includes(progKey);
                        return (
                          <label
                            key={progKey}
                            className={`p-2.5 rounded-md border text-xs cursor-pointer transition-all flex items-start gap-2.5 ${
                              isChecked
                                ? 'bg-teal-50/60 dark:bg-teal-950/30 border-teal-400 dark:border-teal-600 text-slate-900 dark:text-slate-100 ring-1 ring-teal-400/50'
                                : 'bg-slate-50 dark:bg-slate-850 border-slate-200 dark:border-slate-800 text-slate-600 dark:text-slate-400 hover:border-slate-300'
                            }`}
                          >
                            <input
                              type="checkbox"
                              checked={isChecked}
                              onChange={() => toggleProgramSelection(progKey)}
                              className="mt-0.5 rounded border-slate-300 dark:border-slate-700 text-teal-600 focus:ring-teal-500 cursor-pointer"
                            />
                            <div className="min-w-0 flex-1">
                              <div className="font-semibold text-slate-900 dark:text-slate-100 truncate">
                                {prog.name}
                              </div>
                              <div className="flex items-center gap-2 mt-0.5 text-[10px] text-slate-500">
                                {prog.id && prog.id !== prog.name && (
                                  <span className="font-mono bg-slate-200 dark:bg-slate-800 px-1 rounded">
                                    ID: {prog.id}
                                  </span>
                                )}
                                {prog.stages_count !== undefined && (
                                  <span>{prog.stages_count} stage(s)</span>
                                )}
                                {prog.elements_count !== undefined && (
                                  <span>{prog.elements_count} elements</span>
                                )}
                              </div>
                            </div>
                          </label>
                        );
                      })}
                    </div>
                  </div>
                )}

              </div>
            )}

            {/* CM-05: Bulk Folder Importer */}
            {selectedToolId === 'cm05_bulk_import' && (
              <div className="space-y-4">
                <div className="grid grid-cols-1 lg:grid-cols-3 gap-4 items-start">
                  {/* 1. Folder Path Selector & Scan */}
                  <div className="space-y-2">
                    <DirectoryPicker
                      label="Program Folder"
                      tooltip="Select or enter any parent, program, or stage folder. The importer recursively navigates all subfolders and imports concepts and sets in order."
                      value={inputs.cm05_folder_path}
                      onChange={(val) => {
                        handleInputChange('cm05_folder_path', val);
                        if (val && !val.startsWith('[Local')) {
                          handleScanBulkFolder(val, false);
                        }
                      }}
                      allowFileUpload={true}
                      presetDirs={[
                        '/data/exports/dhis2-concepts',
                        '/data/exports/dhis2-concepts/Maternal Inpatient Data',
                        '/data/exports/dhis2-concepts/Neonatal Care Form',
                        '/data/exports/Tests',
                        '/data/exports',
                      ]}
                    />
                    <div className="flex justify-end">
                      <Button
                        variant="outline"
                        size="sm"
                        icon={<RotateCcw className={`w-3.5 h-3.5 ${cm05Scanning ? 'animate-spin' : ''}`} />}
                        disabled={cm05Scanning || !inputs.cm05_folder_path}
                        onClick={() => handleScanBulkFolder(inputs.cm05_folder_path, true)}
                      >
                        {cm05Scanning ? 'Scanning...' : 'Scan Folder'}
                      </Button>
                    </div>
                  </div>

                  {/* 2. Or Upload ZIP archive of concepts */}
                  <div className="space-y-1.5">
                    <FieldLabel
                      label="Concept Archive (.zip)"
                      tooltip="Upload a concept ZIP archive exported from CM-04 to extract and import automatically."
                    />
                    <FileDropzone
                      id="cm05_zip_upload"
                      accept=".zip"
                      filePath={inputs.cm05_folder_path?.endsWith('.zip') ? inputs.cm05_folder_path : ''}
                      uploading={uploadingField === 'cm05_folder_path'}
                      onFileSelect={(selectedFile) => handleFileUpload(selectedFile, 'cm05_folder_path')}
                      onRemove={() => handleInputChange('cm05_folder_path', '')}
                      helperText="Upload a concept zip exported from CM-04 to automatically extract and import"
                    />
                  </div>

                  {/* 3. Report Directory */}
                  <DirectoryPicker
                    label="Report Directory"
                    tooltip="Folder where the bulk import CSV audit report will be saved."
                    value={inputs.cm05_output_dir}
                    onChange={(val) => handleInputChange('cm05_output_dir', val)}
                    helperText="Select or browse the target directory where the bulk import CSV report will be saved"
                  />
                </div>

                {/* 4. Scan Result Summary Card */}
                {cm05ScanResult && (
                  <div className="p-3.5 rounded-lg border border-teal-500/30 bg-teal-50/40 dark:bg-teal-950/20 space-y-2">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        <CheckCircle2 className="w-4 h-4 text-emerald-500" />
                        <span className="text-xs font-semibold text-slate-800 dark:text-slate-100">
                          Folder Scan Ready: {cm05ScanResult.folders_count} folder(s) discovered
                        </span>
                      </div>
                      <div className="flex items-center gap-2">
                        <span className="text-xs px-2 py-0.5 rounded-full bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 font-mono font-semibold">
                          {cm05ScanResult.total_concepts} Concepts
                        </span>
                        <span className="text-xs px-2 py-0.5 rounded-full bg-sky-500/10 text-sky-700 dark:text-sky-400 font-mono font-semibold">
                          {cm05ScanResult.total_sets} Concept Sets
                        </span>
                        <button
                          type="button"
                          onClick={() => setCm05ShowTree(!cm05ShowTree)}
                          className="text-xs text-teal-600 dark:text-teal-400 hover:underline ml-1"
                        >
                          {cm05ShowTree ? 'Hide Order' : 'View Import Order'}
                        </button>
                      </div>
                    </div>
                    <p className="text-[11px] text-slate-500 dark:text-slate-400 font-mono truncate">
                      Resolved Path: {cm05ScanResult.resolved_path}
                    </p>

                    {cm05ShowTree && cm05ScanResult.preview && (
                      <div className="mt-2 pt-2 border-t border-slate-200 dark:border-slate-700/60 max-h-48 overflow-y-auto space-y-1 font-mono text-[11px]">
                        <p className="text-xs font-semibold font-sans text-slate-700 dark:text-slate-300 mb-1">
                          Bottom-Up Import Order (Children Before Parents):
                        </p>
                        {cm05ScanResult.preview.map((step, idx) => (
                          <div key={idx} className="flex items-center justify-between py-0.5 px-2 rounded hover:bg-slate-100 dark:hover:bg-slate-800">
                            <span className="text-slate-700 dark:text-slate-300 truncate">
                              [{idx + 1}] {step.rel_path}
                            </span>
                            <span className="text-slate-400 text-[10px] shrink-0 ml-2">
                              {step.concepts_count} concepts • {step.sets_count} sets
                            </span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}

                <div className="flex items-center gap-2 p-2.5 rounded-lg bg-emerald-500/10 border border-emerald-500/20 text-xs text-emerald-400">
                  <Server className="w-4 h-4 text-emerald-400 shrink-0" />
                  <span>Using saved <strong>OpenMRS 3.x</strong> connection credentials from Settings & Connections.</span>
                </div>
              </div>
            )}

            {/* CM-06: Generate Form Schemas */}
            {selectedToolId === 'cm06_gen_schemas' && (
              <div className="space-y-4">
                <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 items-start">
                {/* 1. DHIS2 Metadata JSON (required) */}
                <div className="p-3.5 rounded-lg border border-slate-200 dark:border-slate-700/60 bg-white dark:bg-slate-900/40 space-y-2">
                  <div className="flex items-center justify-between">
                    <FieldLabel
                      label="Metadata JSON"
                      required
                      tooltip="DHIS2 metadata export JSON file containing program and form definitions."
                    />
                    <button
                      type="button"
                      disabled={cm06LoadingPrograms || !inputs.cm06_metadata_file?.trim()}
                      onClick={() => handleLoadCm06Metadata()}
                      className="inline-flex items-center gap-1.5 px-3 py-1 text-xs font-medium rounded-md bg-teal-600 hover:bg-teal-700 text-white disabled:opacity-50 disabled:cursor-not-allowed transition-colors shadow-sm"
                    >
                      <RefreshCw className={`w-3 h-3 ${cm06LoadingPrograms ? 'animate-spin' : ''}`} />
                      {cm06LoadingPrograms ? 'Loading...' : 'Load Metadata'}
                    </button>
                  </div>
                  <div className="flex flex-col sm:flex-row gap-2">
                    <input
                      type="text"
                      value={inputs.cm06_metadata_file}
                      onChange={(e) => handleInputChange('cm06_metadata_file', e.target.value)}
                      placeholder="/data/uploads/metadata.json or server path"
                      className="flex-1 text-xs px-3 py-2 rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-900 dark:text-slate-100 font-mono"
                    />
                    <label className={`inline-flex items-center justify-center px-3 py-2 text-xs font-medium rounded-md border border-slate-300 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800 cursor-pointer text-slate-700 dark:text-slate-300 shrink-0 ${uploadingField === 'cm06_metadata_file' ? 'opacity-60 cursor-wait' : ''}`}>
                      {uploadingField === 'cm06_metadata_file' ? (
                        <span className="flex items-center gap-1.5">
                          <RefreshCw className="w-3.5 h-3.5 animate-spin text-teal-600" />
                          Uploading...
                        </span>
                      ) : (
                        'Browse...'
                      )}
                      <input
                        type="file"
                        accept=".json"
                        className="hidden"
                        disabled={uploadingField === 'cm06_metadata_file'}
                        onClick={(e) => { e.target.value = null; }}
                        onChange={(e) => {
                          if (e.target.files?.[0]) {
                            handleFileUpload(e.target.files[0], 'cm06_metadata_file');
                          }
                        }}
                      />
                    </label>
                  </div>
                  <div className="flex items-center justify-between text-[11px] pt-0.5">
                    <div className="flex items-center gap-1.5 text-slate-500">
                      <span>Server Quick Pick:</span>
                      <button
                        type="button"
                        onClick={() => {
                          handleInputChange('cm06_metadata_file', '/data/uploads/metadata.json');
                          handleLoadCm06Metadata('/data/uploads/metadata.json');
                        }}
                        className="font-mono text-teal-600 dark:text-teal-400 hover:underline"
                      >
                        /data/uploads/metadata.json
                      </button>
                    </div>
                    {cm06Programs.length > 0 && (
                      <span className="text-teal-600 dark:text-teal-400 font-medium">
                        ✓ Loaded {cm06Programs.length} program(s)
                      </span>
                    )}
                  </div>
                </div>

                {/* 2. OpenMRS 3X Concepts CSV (required) */}
                <div className="p-3.5 rounded-lg border border-slate-200 dark:border-slate-700/60 bg-white dark:bg-slate-900/40 space-y-2">
                  <FieldLabel
                    label="Concepts CSV"
                    required
                    tooltip="OpenMRS 3.x concepts CSV file used to map questions and answers to concept UUIDs."
                  />
                  <div className="flex flex-col sm:flex-row gap-2">
                    <input
                      type="text"
                      value={inputs.cm06_concepts_file}
                      onChange={(e) => handleInputChange('cm06_concepts_file', e.target.value)}
                      placeholder="/data/exports/concepts.csv or /data/uploads/concepts.csv"
                      className="flex-1 text-xs px-3 py-2 rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-900 dark:text-slate-100 font-mono"
                    />
                    <label className={`inline-flex items-center justify-center px-3 py-2 text-xs font-medium rounded-md border border-slate-300 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800 cursor-pointer text-slate-700 dark:text-slate-300 shrink-0 ${uploadingField === 'cm06_concepts_file' ? 'opacity-60 cursor-wait' : ''}`}>
                      {uploadingField === 'cm06_concepts_file' ? (
                        <span className="flex items-center gap-1.5">
                          <RefreshCw className="w-3.5 h-3.5 animate-spin text-teal-600" />
                          Uploading...
                        </span>
                      ) : (
                        'Browse...'
                      )}
                      <input
                        type="file"
                        accept=".csv"
                        className="hidden"
                        disabled={uploadingField === 'cm06_concepts_file'}
                        onClick={(e) => { e.target.value = null; }}
                        onChange={(e) => {
                          if (e.target.files?.[0]) {
                            handleFileUpload(e.target.files[0], 'cm06_concepts_file');
                          }
                        }}
                      />
                    </label>
                  </div>
                  <div className="flex items-center gap-1.5 text-[11px] text-slate-500 pt-0.5">
                    <span>Server Quick Pick:</span>
                    <button
                      type="button"
                      onClick={() => handleInputChange('cm06_concepts_file', '/data/uploads/concepts.csv')}
                      className="font-mono text-teal-600 dark:text-teal-400 hover:underline"
                    >
                      /data/uploads/concepts.csv
                    </button>
                  </div>
                </div>
                </div>

                {/* 3, 4 & 5. Data Dictionary, Output Directory & Schema Overrides */}
                {renderSchemaDictionaryAndOverrides('cm06', {
                  placeholder: '/data/uploads/data_dictionary.xlsx',
                  outputHint: 'Target directory where generated .form.json and mapping CSV reports will be saved',
                  overrideHint: 'Optional OpenMRS Encounter Type UUID override for generated schemas',
                })}

                <div className="border-t border-slate-200 dark:border-slate-700/60 my-2" />

                <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 items-start">
                {/* 6. Select Program */}
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between">
                    <label className="text-xs font-semibold text-slate-800 dark:text-slate-200">
                      Select Program: <span className="text-rose-500">*</span>
                    </label>
                    {cm06Programs.length > 0 && (
                      <span className="text-[11px] text-slate-500 dark:text-slate-400">
                        {cm06Programs.length} program(s) loaded
                      </span>
                    )}
                  </div>
                  {cm06Programs.length > 0 ? (
                    <select
                      value={inputs.cm06_program_name}
                      onChange={(e) => handleSelectCm06Program(e.target.value)}
                      className="w-full text-xs px-3 py-2.5 rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-900 dark:text-slate-100 font-medium focus:ring-2 focus:ring-teal-500"
                    >
                      {cm06Programs.map((p) => (
                        <option key={p.id || p.name} value={p.name}>
                          {p.name} ({p.stages_count || p.stages?.length || 0} stage{p.stages_count === 1 ? '' : 's'})
                        </option>
                      ))}
                    </select>
                  ) : (
                    <div className="flex gap-2">
                      <TextInput
                        value={inputs.cm06_program_name}
                        onChange={(e) => handleInputChange('cm06_program_name', e.target.value)}
                        placeholder="Load metadata above to pick a program, or enter program name..."
                      />
                      <button
                        type="button"
                        onClick={() => handleLoadCm06Metadata()}
                        disabled={!inputs.cm06_metadata_file?.trim() || cm06LoadingPrograms}
                        className="px-3 py-2 text-xs font-medium rounded-md bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 border border-slate-300 dark:border-slate-700 hover:bg-slate-200 shrink-0"
                      >
                        Load Programs
                      </button>
                    </div>
                  )}
                </div>

                {/* 7. Program Stages */}
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between">
                    <FieldLabel
                      label="Program Stages"
                      tooltip="Form stages found inside the selected DHIS2 program."
                    />
                    {cm06Stages.length > 0 && (
                      <span className="text-[11px] font-mono text-teal-600 dark:text-teal-400 font-semibold">
                        {cm06Stages.length} stage(s)
                      </span>
                    )}
                  </div>
                  <div className="p-3 rounded-lg border border-slate-200 dark:border-slate-700/60 bg-slate-50 dark:bg-slate-900/60 max-h-52 overflow-y-auto space-y-1 font-mono text-xs">
                    {cm06Stages.length > 0 ? (
                      cm06Stages.map((stageName, idx) => (
                        <div
                          key={idx}
                          className="flex items-center gap-2 py-1 px-2.5 rounded bg-white dark:bg-slate-800/80 border border-slate-200/50 dark:border-slate-700/50"
                        >
                          <span className="text-slate-400 text-[10px] w-6 shrink-0 font-sans font-semibold">
                            [{idx + 1}]
                          </span>
                          <span className="text-slate-800 dark:text-slate-200 font-sans text-xs">
                            {stageName}
                          </span>
                        </div>
                      ))
                    ) : (
                      <div className="py-4 text-center text-slate-400 dark:text-slate-500 font-sans text-xs italic">
                        {inputs.cm06_metadata_file
                          ? '(no stages found for selected program)'
                          : '(please load DHIS2 metadata JSON above to view program stages)'}
                      </div>
                    )}
                  </div>
                </div>
                </div>
              </div>
            )}

            {/* CM-07: Export All Concepts */}
            {selectedToolId === 'cm07_export_all' && (
              <div className="space-y-4">
                <div>
                  <FieldLabel
                    label="Export Format"
                    tooltip="Choose tabular CSV (for Excel) or hierarchical JSON for exporting all concepts."
                  />
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div
                      onClick={() => {
                        handleInputChange('cm07_format', 'csv');
                        const currentName = inputs.cm07_output_filename || 'openmrs_all_concepts.csv';
                        if (currentName.endsWith('.json')) {
                          handleInputChange('cm07_output_filename', currentName.replace(/\.json$/i, '.csv'));
                        }
                      }}
                      className={`cursor-pointer rounded-xl border p-4 transition-all flex items-start gap-3 select-none ${
                        (inputs.cm07_format || 'csv') === 'csv'
                          ? 'border-emerald-500 bg-emerald-50/50 dark:bg-emerald-950/30 ring-2 ring-emerald-500/20'
                          : 'border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 hover:border-slate-300 dark:hover:border-slate-700'
                      }`}
                    >
                      <input
                        type="radio"
                        id="cm07_fmt_csv"
                        name="cm07_format"
                        value="csv"
                        checked={(inputs.cm07_format || 'csv') === 'csv'}
                        onChange={() => {
                          handleInputChange('cm07_format', 'csv');
                          const currentName = inputs.cm07_output_filename || 'openmrs_all_concepts.csv';
                          if (currentName.endsWith('.json')) {
                            handleInputChange('cm07_output_filename', currentName.replace(/\.json$/i, '.csv'));
                          }
                        }}
                        className="mt-1 h-4 w-4 text-emerald-600 focus:ring-emerald-500 border-slate-300 dark:border-slate-700"
                      />
                      <div className="flex-1 min-w-0">
                        <div className="flex items-center gap-2">
                          <FileSpreadsheet className="w-4 h-4 text-emerald-600 dark:text-emerald-400 shrink-0" />
                          <span className="text-sm font-semibold text-slate-900 dark:text-slate-100">
                            CSV Format (.csv)
                          </span>
                          <span className="px-1.5 py-0.5 rounded text-[10px] font-bold bg-emerald-100 text-emerald-700 dark:bg-emerald-900/50 dark:text-emerald-300">
                            Standard
                          </span>
                        </div>
                        <p className="text-xs text-slate-500 dark:text-slate-400 mt-1 leading-relaxed">
                          Tabular export compatible with Excel and Google Sheets. Columns: Fully Specified Name, Short Name, UUID, Concept ID, Datatype, Concept Class, Answers.
                        </p>
                      </div>
                    </div>

                    <div
                      onClick={() => {
                        handleInputChange('cm07_format', 'json');
                        const currentName = inputs.cm07_output_filename || 'openmrs_all_concepts.csv';
                        if (currentName.endsWith('.csv')) {
                          handleInputChange('cm07_output_filename', currentName.replace(/\.csv$/i, '.json'));
                        }
                      }}
                      className={`cursor-pointer rounded-xl border p-4 transition-all flex items-start gap-3 select-none ${
                        inputs.cm07_format === 'json'
                          ? 'border-emerald-500 bg-emerald-50/50 dark:bg-emerald-950/30 ring-2 ring-emerald-500/20'
                          : 'border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 hover:border-slate-300 dark:hover:border-slate-700'
                      }`}
                    >
                      <input
                        type="radio"
                        id="cm07_fmt_json"
                        name="cm07_format"
                        value="json"
                        checked={inputs.cm07_format === 'json'}
                        onChange={() => {
                          handleInputChange('cm07_format', 'json');
                          const currentName = inputs.cm07_output_filename || 'openmrs_all_concepts.csv';
                          if (currentName.endsWith('.csv')) {
                            handleInputChange('cm07_output_filename', currentName.replace(/\.csv$/i, '.json'));
                          }
                        }}
                        className="mt-1 h-4 w-4 text-emerald-600 focus:ring-emerald-500 border-slate-300 dark:border-slate-700"
                      />
                      <div className="flex-1 min-w-0">
                        <div className="flex items-center gap-2">
                          <Code className="w-4 h-4 text-sky-600 dark:text-sky-400 shrink-0" />
                          <span className="text-sm font-semibold text-slate-900 dark:text-slate-100">
                            JSON Format (.json)
                          </span>
                        </div>
                        <p className="text-xs text-slate-500 dark:text-slate-400 mt-1 leading-relaxed">
                          Hierarchical clean JSON structure preserving concept definitions, multilingual names, UUIDs, concept IDs, datatypes, and answer links.
                        </p>
                      </div>
                    </div>
                  </div>
                </div>

                <div className="flex items-center gap-2 p-2.5 rounded-lg bg-emerald-500/10 border border-emerald-500/20 text-xs text-emerald-400">
                  <Server className="w-4 h-4 text-emerald-400 shrink-0" />
                  <span>Using saved <strong>OpenMRS 3.x</strong> connection credentials from Settings & Connections.</span>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-start">
                  <DirectoryPicker
                    label="Output Directory"
                    tooltip="Folder where the exported server concepts file will be saved."
                    value={inputs.cm07_output_dir}
                    onChange={(val) => handleInputChange('cm07_output_dir', val)}
                  />
                  <TextInput
                    label="Output Filename"
                    tooltip={`Name of the exported file saved inside ${inputs.cm07_output_dir || '/data/exports'}.`}
                    value={inputs.cm07_output_filename || (inputs.cm07_format === 'json' ? 'openmrs_all_concepts.json' : 'openmrs_all_concepts.csv')}
                    onChange={(e) => handleInputChange('cm07_output_filename', e.target.value)}
                    placeholder={inputs.cm07_format === 'json' ? 'openmrs_all_concepts.json' : 'openmrs_all_concepts.csv'}
                  />
                </div>
              </div>
            )}

            {/* CM-08: Enhanced Form Generator */}
            {selectedToolId === 'cm08_enhanced_gen' && (
              <div className="space-y-4">
                <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 items-start">
                {/* 1. DHIS2 Metadata JSON */}
                <div className="p-3.5 rounded-lg border border-slate-200 dark:border-slate-700/60 bg-white dark:bg-slate-900/40 space-y-2">
                  <FieldLabel
                    label="Metadata JSON"
                    required
                    tooltip="DHIS2 metadata export JSON file containing programs and stages to extract."
                  />
                  <div className="flex flex-col sm:flex-row gap-2">
                    <input
                      type="text"
                      value={inputs.cm08_metadata_file}
                      onChange={(e) => handleInputChange('cm08_metadata_file', e.target.value)}
                      placeholder="/data/uploads/metadata.json"
                      className="flex-1 text-xs px-3 py-2 rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-900 dark:text-slate-100 font-mono"
                    />
                    <label className={`inline-flex items-center justify-center px-3 py-2 text-xs font-medium rounded-md border border-slate-300 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800 cursor-pointer text-slate-700 dark:text-slate-300 shrink-0 ${uploadingField === 'cm08_metadata_file' ? 'opacity-60 cursor-wait' : ''}`}>
                      {uploadingField === 'cm08_metadata_file' ? (
                        <span className="flex items-center gap-1.5">
                          <RefreshCw className="w-3.5 h-3.5 animate-spin text-teal-600" />
                          Uploading...
                        </span>
                      ) : (
                        'Browse...'
                      )}
                      <input
                        type="file"
                        accept=".json"
                        className="hidden"
                        disabled={uploadingField === 'cm08_metadata_file'}
                        onClick={(e) => { e.target.value = null; }}
                        onChange={(e) => {
                          if (e.target.files?.[0]) {
                            handleFileUpload(e.target.files[0], 'cm08_metadata_file');
                          }
                        }}
                      />
                    </label>
                    <button
                      type="button"
                      onClick={() => handleLoadCm08Metadata()}
                      disabled={!inputs.cm08_metadata_file?.trim() || cm08LoadingPrograms}
                      className="inline-flex items-center justify-center px-3 py-2 text-xs font-medium rounded-md bg-teal-600 hover:bg-teal-700 disabled:opacity-50 text-white shrink-0 transition-colors"
                    >
                      {cm08LoadingPrograms ? (
                        <span className="flex items-center gap-1.5">
                          <RefreshCw className="w-3.5 h-3.5 animate-spin text-white" />
                          Loading...
                        </span>
                      ) : (
                        'Load Metadata'
                      )}
                    </button>
                  </div>
                  <div className="flex items-center justify-between text-[11px] pt-0.5">
                    <div className="flex items-center gap-1.5 text-slate-500">
                      <span>Server Quick Pick:</span>
                      <button
                        type="button"
                        onClick={() => {
                          handleInputChange('cm08_metadata_file', '/data/uploads/metadata.json');
                          handleLoadCm08Metadata('/data/uploads/metadata.json');
                        }}
                        className="font-mono text-teal-600 dark:text-teal-400 hover:underline"
                      >
                        /data/uploads/metadata.json
                      </button>
                    </div>
                    {cm08Programs.length > 0 && (
                      <span className="text-teal-600 dark:text-teal-400 font-medium">
                        ✓ Loaded {cm08Programs.length} program(s)
                      </span>
                    )}
                  </div>
                </div>

                {/* 2. Concepts CSV */}
                <div className="p-3.5 rounded-lg border border-slate-200 dark:border-slate-700/60 bg-white dark:bg-slate-900/40 space-y-2">
                  <FieldLabel
                    label="Concepts CSV"
                    required
                    tooltip="OpenMRS 3.x concepts CSV export used to match concept names and UUIDs."
                  />
                  <div className="flex flex-col sm:flex-row gap-2">
                    <input
                      type="text"
                      value={inputs.cm08_concepts_file}
                      onChange={(e) => handleInputChange('cm08_concepts_file', e.target.value)}
                      placeholder="/data/exports/openmrs_all_concepts.csv or /data/uploads/concepts.csv"
                      className="flex-1 text-xs px-3 py-2 rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-900 dark:text-slate-100 font-mono"
                    />
                    <label className={`inline-flex items-center justify-center px-3 py-2 text-xs font-medium rounded-md border border-slate-300 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800 cursor-pointer text-slate-700 dark:text-slate-300 shrink-0 ${uploadingField === 'cm08_concepts_file' ? 'opacity-60 cursor-wait' : ''}`}>
                      {uploadingField === 'cm08_concepts_file' ? (
                        <span className="flex items-center gap-1.5">
                          <RefreshCw className="w-3.5 h-3.5 animate-spin text-teal-600" />
                          Uploading...
                        </span>
                      ) : (
                        'Browse...'
                      )}
                      <input
                        type="file"
                        accept=".csv"
                        className="hidden"
                        disabled={uploadingField === 'cm08_concepts_file'}
                        onClick={(e) => { e.target.value = null; }}
                        onChange={(e) => {
                          if (e.target.files?.[0]) {
                            handleFileUpload(e.target.files[0], 'cm08_concepts_file');
                          }
                        }}
                      />
                    </label>
                  </div>
                  <div className="flex items-center gap-1.5 text-[11px] text-slate-500 pt-0.5">
                    <span>Server Quick Pick:</span>
                    <button
                      type="button"
                      onClick={() => handleInputChange('cm08_concepts_file', '/data/exports/openmrs_all_concepts.csv')}
                      className="font-mono text-teal-600 dark:text-teal-400 hover:underline"
                    >
                      /data/exports/openmrs_all_concepts.csv
                    </button>
                    <span className="text-slate-300 dark:text-slate-700">|</span>
                    <button
                      type="button"
                      onClick={() => handleInputChange('cm08_concepts_file', '/data/uploads/concepts.csv')}
                      className="font-mono text-teal-600 dark:text-teal-400 hover:underline"
                    >
                      /data/uploads/concepts.csv
                    </button>
                  </div>
                </div>
                </div>

                {/* 3, 4 & 5. Data Dictionary, Output Directory & Schema Overrides */}
                {renderSchemaDictionaryAndOverrides('cm08', {
                  placeholder: '/data/uploads/NCF_DD.xlsx',
                  outputHint: 'Target directory where enhanced form schemas with rules will be saved',
                  overrideHint: 'Optional OpenMRS Encounter Type UUID override for enhanced schemas',
                })}

                <div className="border-t border-slate-200 dark:border-slate-700/60 my-2" />

                <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 items-start">
                {/* 6. Select Program */}
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between">
                    <label className="text-xs font-semibold text-slate-800 dark:text-slate-200">
                      Select Program: <span className="text-rose-500">*</span>
                    </label>
                    {cm08Programs.length > 0 && (
                      <span className="text-[11px] text-slate-500 dark:text-slate-400">
                        {cm08Programs.length} program(s) loaded
                      </span>
                    )}
                  </div>
                  {cm08Programs.length > 0 ? (
                    <select
                      value={inputs.cm08_program_name}
                      onChange={(e) => handleSelectCm08Program(e.target.value)}
                      className="w-full text-xs px-3 py-2.5 rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-900 dark:text-slate-100 font-medium focus:ring-2 focus:ring-teal-500"
                    >
                      {cm08Programs.map((p) => (
                        <option key={p.id || p.name} value={p.name}>
                          {p.name} ({p.stages_count || p.stages?.length || 0} stage{p.stages_count === 1 ? '' : 's'})
                        </option>
                      ))}
                    </select>
                  ) : (
                    <div className="flex gap-2">
                      <TextInput
                        value={inputs.cm08_program_name}
                        onChange={(e) => handleInputChange('cm08_program_name', e.target.value)}
                        placeholder="Load metadata above to pick a program, or enter program name..."
                      />
                      <button
                        type="button"
                        onClick={() => handleLoadCm08Metadata()}
                        disabled={!inputs.cm08_metadata_file?.trim() || cm08LoadingPrograms}
                        className="px-3 py-2 text-xs font-medium rounded-md bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 border border-slate-300 dark:border-slate-700 hover:bg-slate-200 shrink-0"
                      >
                        Load Programs
                      </button>
                    </div>
                  )}
                </div>

                {/* 7. Program Stages */}
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between">
                    <FieldLabel
                      label="Program Stages"
                      tooltip="Form stages found inside the selected DHIS2 program."
                    />
                    {cm08Stages.length > 0 && (
                      <span className="text-[11px] font-mono text-teal-600 dark:text-teal-400 font-semibold">
                        {cm08Stages.length} stage(s)
                      </span>
                    )}
                  </div>
                  <div className="p-3 rounded-lg border border-slate-200 dark:border-slate-700/60 bg-slate-50 dark:bg-slate-900/60 max-h-52 overflow-y-auto space-y-1 font-mono text-xs">
                    {cm08Stages.length > 0 ? (
                      cm08Stages.map((stageName, idx) => (
                        <div
                          key={idx}
                          className="flex items-center gap-2 py-1 px-2.5 rounded bg-white dark:bg-slate-800/80 border border-slate-200/50 dark:border-slate-700/50"
                        >
                          <span className="text-slate-400 text-[10px] w-6 shrink-0 font-sans font-semibold">
                            [{idx + 1}]
                          </span>
                          <span className="text-slate-800 dark:text-slate-200 font-sans text-xs">
                            {stageName}
                          </span>
                        </div>
                      ))
                    ) : (
                      <div className="py-4 text-center text-slate-400 dark:text-slate-500 font-sans text-xs italic">
                        {inputs.cm08_metadata_file
                          ? '(no stages found for selected program)'
                          : '(please load DHIS2 metadata JSON above to view program stages)'}
                      </div>
                    )}
                  </div>
                </div>
                </div>
              </div>
            )}



            {/* CM-09: Export Form Concepts */}
            {selectedToolId === 'cm09_export_form_concepts' && (
              <div className="space-y-4">
                <div className="flex items-center gap-2 p-2.5 rounded-lg bg-emerald-500/10 border border-emerald-500/20 text-xs text-emerald-400">
                  <Server className="w-4 h-4 text-emerald-400 shrink-0" />
                  <span>Using saved <strong>OpenMRS 3.x</strong> connection credentials from Settings & Connections.</span>
                </div>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-start">
                  <DirectoryPicker
                    label="Forms Folder"
                    tooltip="Folder containing .form.json schemas from which concepts will be extracted."
                    value={inputs.cm09_forms_dir}
                    onChange={(val) => handleInputChange('cm09_forms_dir', val)}
                    helperText="Select or browse the directory containing .form.json schemas"
                    presetDirs={[
                      '/data/schemas/Maternal Inpatient Data',
                      '/data/schemas/Neonatal Care Form',
                      '/data/schemas',
                      '/data/schemas/enhanced',
                    ]}
                  />
                  <DirectoryPicker
                    label="Output Directory"
                    tooltip="Folder where extracted concept JSON files will be saved."
                    value={inputs.cm09_output_dir}
                    onChange={(val) => handleInputChange('cm09_output_dir', val)}
                    helperText="Select or browse the destination directory where extracted concept JSON files will be saved"
                    presetDirs={[
                      '/data/exports/form-concepts',
                      '/data/exports',
                    ]}
                  />
                </div>
              </div>
            )}

            {/* CM-10: Batch Import Form Schemas */}
            {selectedToolId === 'cm10_import_schemas' && (
              <div className="space-y-4">
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-stretch">
                  <DirectoryPicker
                    label="Forms Path"
                    tooltip="Folder or .form.json file containing form schemas to import into OpenMRS 3.x."
                    value={inputs.cm10_forms_dir}
                    onChange={(val) => handleInputChange('cm10_forms_dir', val)}
                    helperText="Select or browse the directory or JSON file containing form schema(s) to import into OpenMRS 3.x"
                    allowFileUpload={true}
                    presetDirs={[
                      '/data/schemas/Maternal Inpatient Data',
                      '/data/schemas/Neonatal Care Form',
                      '/data/schemas',
                      '/data/schemas/enhanced',
                    ]}
                  />
                  <div className="flex items-center gap-2 p-2.5 rounded-lg bg-emerald-500/10 border border-emerald-500/20 text-xs text-emerald-400">
                    <Server className="w-4 h-4 text-emerald-400 shrink-0" />
                    <span>Using saved <strong>OpenMRS 3.x</strong> connection credentials from Settings & Connections.</span>
                  </div>
                </div>
              </div>
            )}

            {/* CM-14: Import Concept Drug Formulations */}
            {selectedToolId === 'cm14_import_drugs' && (
              <div className="space-y-4">
                {/* 1. Format selector */}
                <div className="space-y-1.5">
                  <FieldLabel
                    label="File Format"
                    required
                    tooltip="Choose whether your drug formulations upload uses OpenMRS Initializer CSV or JSON format."
                  />
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <button
                      type="button"
                      onClick={() => handleInputChange('cm14_format', 'csv')}
                      className={`flex items-center gap-3 p-3 rounded-xl border text-left transition-all cursor-pointer ${
                        inputs.cm14_format === 'csv'
                          ? 'bg-teal-50 dark:bg-teal-950/40 border-teal-500 text-teal-800 dark:text-teal-200 shadow-2xs ring-1 ring-teal-500/30'
                          : 'bg-white dark:bg-slate-850 border-slate-200 dark:border-slate-800 text-slate-600 dark:text-slate-400 hover:bg-slate-50 dark:hover:bg-slate-800'
                      }`}
                    >
                      <div className={`p-2 rounded-lg ${inputs.cm14_format === 'csv' ? 'bg-teal-600 text-white' : 'bg-slate-100 dark:bg-slate-800 text-slate-500'}`}>
                        <FileSpreadsheet className="w-4 h-4" />
                      </div>
                      <div className="text-xs font-bold text-slate-800 dark:text-slate-200">CSV Formulations (.csv)</div>
                    </button>
                    <button
                      type="button"
                      onClick={() => handleInputChange('cm14_format', 'json')}
                      className={`flex items-center gap-3 p-3 rounded-xl border text-left transition-all cursor-pointer ${
                        inputs.cm14_format === 'json'
                          ? 'bg-teal-50 dark:bg-teal-950/40 border-teal-500 text-teal-800 dark:text-teal-200 shadow-2xs ring-1 ring-teal-500/30'
                          : 'bg-white dark:bg-slate-850 border-slate-200 dark:border-slate-800 text-slate-600 dark:text-slate-400 hover:bg-slate-50 dark:hover:bg-slate-800'
                      }`}
                    >
                      <div className={`p-2 rounded-lg ${inputs.cm14_format === 'json' ? 'bg-teal-600 text-white' : 'bg-slate-100 dark:bg-slate-800 text-slate-500'}`}>
                        <Code className="w-4 h-4" />
                      </div>
                      <div className="text-xs font-bold text-slate-800 dark:text-slate-200">JSON Formulations (.json)</div>
                    </button>
                  </div>
                </div>

                {/* 2. Unified File Upload / Dropzone */}
                <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 items-start">
                  <div className="space-y-1.5">
                    <FieldLabel
                      htmlFor="cm14_file_input"
                      label={inputs.cm14_format === 'json' ? 'Formulations JSON' : 'Formulations CSV'}
                      required
                      tooltip="Upload or choose a drug formulations spreadsheet or JSON file matching the selected format."
                    />
                    <FileDropzone
                      id="cm14_file_input"
                      accept={inputs.cm14_format === 'json' ? '.json,.zip' : '.csv,.zip'}
                      filePath={inputs.cm14_path}
                      uploading={uploadingField === 'cm14_path'}
                      onFileSelect={(selectedFile) => handleFileUpload(selectedFile, 'cm14_path')}
                      onRemove={() => handleInputChange('cm14_path', '')}
                      helperText={
                        inputs.cm14_format === 'json'
                          ? 'Drag & drop JSON file with drug formulations or click to upload'
                          : 'Drag & drop CSV file with Initializer drug formulations or click to upload'
                      }
                    />

                    {/* Server quick-pick shortcuts */}
                    <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-slate-500 pt-0.5">
                      <span className="font-medium">Quick Pick:</span>
                      <button
                        type="button"
                        onClick={() =>
                          handleInputChange(
                            'cm14_path',
                            inputs.cm14_format === 'json'
                              ? '/data/uploads/drug_formulations.json'
                              : '/data/uploads/drugs/drug_formulations.csv'
                          )
                        }
                        className="font-mono text-teal-600 dark:text-teal-400 hover:underline"
                      >
                        {inputs.cm14_format === 'json'
                          ? '/data/uploads/drug_formulations.json'
                          : '/data/uploads/drugs/drug_formulations.csv'}
                      </button>
                    </div>
                  </div>

                  {/* Custom server path & Report Directory */}
                  <div className="space-y-3">
                    <TextInput
                      label="Custom Server Path"
                      tooltip="Optional server file or directory path for drug formulations instead of uploading a file."
                      value={inputs.cm14_path}
                      onChange={(e) => handleInputChange('cm14_path', e.target.value)}
                      placeholder={
                        inputs.cm14_format === 'json'
                          ? '/data/uploads/drug_formulations.json'
                          : '/data/uploads/drugs/drug_formulations.csv'
                      }
                    />
                    <DirectoryPicker
                      label="Report Directory"
                      tooltip="Folder where the drug import execution audit CSV report will be saved."
                      value={inputs.cm14_output_dir}
                      onChange={(val) => handleInputChange('cm14_output_dir', val)}
                      presetDirs={[
                        '/data/exports/drug-reports',
                        '/data/exports',
                      ]}
                    />
                  </div>
                </div>

                {/* 3. Expected Schema Guide (collapsible to avoid form clutter) */}
                <AdvancedOptionsPanel
                  title={inputs.cm14_format === 'json' ? 'Expected JSON Schema Reference' : 'Expected CSV Columns Reference'}
                  hint="Click Customize Options to inspect required drug formulation column names and example format."
                  defaultOpen={false}
                  summaryChips={[
                    { label: 'Format', value: inputs.cm14_format === 'json' ? 'JSON Array' : 'Initializer CSV' },
                    { label: 'Required', value: inputs.cm14_format === 'json' ? 'name, concept, dosageForm' : 'Name, Concept Drug, Dosage Form' },
                  ]}
                >
                  {inputs.cm14_format === 'json' ? (
                    <div className="space-y-2 text-xs text-slate-600 dark:text-slate-400">
                      <pre className="font-mono text-[11px] text-teal-600 dark:text-teal-400 bg-slate-100 dark:bg-slate-800/80 p-2.5 rounded-lg overflow-x-auto">
{`[
  {
    "name": "Oxytocin 10 IU/mL injection",
    "concept": "Oxytocin",
    "dosageForm": "Solution for injection",
    "strength": "10 IU/mL",
    "combination": false
  }
]`}
                      </pre>
                      <p className="text-[11px] text-slate-500 dark:text-slate-400">
                        Supports direct properties (<code className="font-mono">name, concept, dosageForm, strength, description, combination</code>) or Initializer columns. Missing dosage forms are auto-created.
                      </p>
                    </div>
                  ) : (
                    <div className="space-y-1.5 text-xs text-slate-600 dark:text-slate-400">
                      <p>
                        <code className="text-teal-600 dark:text-teal-400 font-mono">Uuid, Name, Concept Drug, Concept Dosage Form, Strength</code>
                      </p>
                      <p className="text-[11px] text-slate-500 dark:text-slate-400">
                        Optional: <code className="font-mono">Description, Void/Retire, Maximum daily dose, Minimum daily dose</code>. Accepts UUIDs, exact names, or <code>@Class|Name</code> references.
                      </p>
                    </div>
                  )}
                </AdvancedOptionsPanel>
              </div>
            )}

            {/* CM-18: OpenMRS 3 Tabular Form & Live In-Form Table Importer */}
            {selectedToolId === 'cm18_o3_tabular' && (
              <div className="space-y-4">
                {/* 1. Scope selector */}
                <div className="space-y-1.5">
                  <FieldLabel
                    label="Import Scope"
                    tooltip="Accepts OpenMRS 3 packages (LCG_openmrs3_import.zip) or Bahmni CSV tabular ZIPs (LCG_bahmni_import.zip, APH, Preeclampsia, CPAP). Full Import imports concepts, publishes the O3 form, and deploys the live in-form table."
                  />
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <button
                      type="button"
                      onClick={() => handleInputChange('cm18_config_only', false)}
                      className={`px-3.5 py-2.5 rounded-xl border text-left transition-all cursor-pointer ${
                        !inputs.cm18_config_only
                          ? 'bg-teal-50 dark:bg-teal-950/40 border-teal-500 ring-1 ring-teal-500/30'
                          : 'bg-white dark:bg-slate-850 border-slate-200 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-800'
                      }`}
                    >
                      <div className="text-xs font-bold text-slate-800 dark:text-slate-200">Full Import (Concepts + Form + Table)</div>
                    </button>
                    <button
                      type="button"
                      onClick={() => handleInputChange('cm18_config_only', true)}
                      className={`px-3.5 py-2.5 rounded-xl border text-left transition-all cursor-pointer ${
                        inputs.cm18_config_only
                          ? 'bg-teal-50 dark:bg-teal-950/40 border-teal-500 ring-1 ring-teal-500/30'
                          : 'bg-white dark:bg-slate-850 border-slate-200 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-800'
                      }`}
                    >
                      <div className="text-xs font-bold text-slate-800 dark:text-slate-200">Form &amp; Live Table Only</div>
                    </button>
                  </div>
                </div>

                {/* 2. Package Upload, Server Path & Output Directory */}
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-start">
                  <FileDropzone
                    id="cm18_package_input"
                    label="Tabular Package"
                    tooltip="Upload LCG_openmrs3_import.zip, LCG_bahmni_import.zip, or any tabular chart ZIP / .form.json."
                    accept=".zip,.json"
                    filePath={inputs.cm18_folder}
                    uploading={uploadingField === 'cm18_folder'}
                    onFileSelect={(file) => handleFileUpload(file, 'cm18_folder')}
                    onRemove={() => handleInputChange('cm18_folder', '')}
                  />
                  <div className="space-y-3">
                    <TextInput
                      label="Package Path"
                      tooltip="Optional local server path to a ZIP archive or folder instead of uploading."
                      value={inputs.cm18_folder}
                      onChange={(e) => handleInputChange('cm18_folder', e.target.value)}
                      placeholder="/data/uploads/LCG_openmrs3_import.zip"
                    />
                    <DirectoryPicker
                      label="Output Directory"
                      tooltip="Folder where the generated O3 form schema, uuid_map.csv, imnid-tabular-o3.js, and result ZIP are saved."
                      value={inputs.cm18_output_dir}
                      onChange={(val) => handleInputChange('cm18_output_dir', val)}
                      presetDirs={['/data/exports/openmrs3-tabular-import', '/data/exports']}
                    />
                  </div>
                </div>

                {/* 3. Core Options */}
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3 items-start">
                  <OptionCard
                    id="cm18-publish-form"
                    title="Auto-Publish O3 Form"
                    tooltip="Publish immediately so it appears in Patient Chart → Forms."
                    checked={Boolean(inputs.cm18_publish_form)}
                    onChange={(e) => handleInputChange('cm18_publish_form', e.target.checked)}
                  />
                  <OptionCard
                    id="cm18-allow-decimal"
                    title="Auto-Enable Allow Decimal"
                    tooltip="Enables decimal input on numeric concepts like Temperature (36.5 °C)."
                    disabled={inputs.cm18_config_only}
                    checked={Boolean(inputs.cm18_auto_allow_decimal)}
                    onChange={(e) => handleInputChange('cm18_auto_allow_decimal', e.target.checked)}
                  />
                </div>

                {/* 4. Live In-Form Table Deployment (O3 SPA) */}
                <OptionCard
                  id="cm18-deploy-spa"
                  title="Deploy Live In-Form Table to O3 SPA"
                  tooltip="Auto-injects imnid-tabular-o3.js into OpenMRS 3 SPA index.html via SSH/Docker with backup & rollback (also saved in ZIP for manual install)."
                  checked={Boolean(inputs.cm18_deploy_spa_ssh)}
                  onChange={(e) => handleInputChange('cm18_deploy_spa_ssh', e.target.checked)}
                  footer={
                    inputs.cm18_deploy_spa_ssh ? (
                      <div className="grid grid-cols-1 md:grid-cols-3 gap-3 pt-1 items-start">
                        <Select
                          label="O3 Host Platform"
                          tooltip="Choose whether OpenMRS 3 frontend SPA runs in Ubuntu Docker, Windows Docker, or Linux Bare-Metal."
                          value={inputs.cm18_deployment_type}
                          onChange={(e) => handleInputChange('cm18_deployment_type', e.target.value)}
                          options={[
                            { value: 'docker', label: 'Ubuntu / Linux Docker (Recommended)' },
                            { value: 'centos', label: 'Linux Bare-Metal (Nginx / Apache)' },
                            { value: 'windows_docker', label: 'Windows Docker Desktop' },
                          ]}
                        />
                        <TextInput
                          label="Container Name"
                          tooltip="Optional O3 frontend Docker container name (leave blank to auto-discover frontend/nginx container)."
                          value={inputs.cm18_docker_container}
                          onChange={(e) => handleInputChange('cm18_docker_container', e.target.value)}
                          placeholder="Blank = Auto-Discover"
                        />
                        <TextInput
                          label="SPA Directory"
                          tooltip="Optional folder containing OpenMRS 3 SPA index.html (leave blank to auto-discover)."
                          value={inputs.cm18_spa_dir}
                          onChange={(e) => handleInputChange('cm18_spa_dir', e.target.value)}
                          placeholder="Blank = Auto-Discover"
                        />
                      </div>
                    ) : null
                  }
                />

                {/* 5. Advanced Overrides */}
                <AdvancedOptionsPanel
                  title="Encounter Type & Server Overrides"
                  hint="Leave blank to auto-detect encounterType and use saved OpenMRS 3 & SSH vault connections"
                  isModified={Boolean(inputs.cm18_encounter_type || inputs.cm18_base_url || inputs.cm18_ssh_host || inputs.cm18_ssh_user)}
                  summaryChips={[
                    { label: 'Encounter Type', value: inputs.cm18_encounter_type ? 'Custom' : 'Auto', modified: Boolean(inputs.cm18_encounter_type) },
                    { label: 'O3 Server', value: inputs.cm18_base_url ? 'Custom' : 'Saved Vault', modified: Boolean(inputs.cm18_base_url) },
                    { label: 'SSH Host', value: inputs.cm18_ssh_host ? 'Custom' : 'Saved Vault', modified: Boolean(inputs.cm18_ssh_host) },
                  ]}
                  onReset={() =>
                    setInputs((prev) => ({
                      ...prev,
                      cm18_encounter_type: '',
                      cm18_base_url: '',
                      cm18_ssh_host: '',
                      cm18_ssh_user: '',
                      cm18_ssh_password: '',
                    }))
                  }
                >
                  <div className="space-y-3">
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-3 items-start">
                      <TextInput
                        label="Encounter Type"
                        tooltip="Optional Encounter Type name or UUID (leave blank to auto-select Delivery Encounter for WHO LCG, or Consultation for other charts)."
                        value={inputs.cm18_encounter_type}
                        onChange={(e) => handleInputChange('cm18_encounter_type', e.target.value)}
                        placeholder="Blank = Delivery Encounter (LCG) / Auto"
                      />
                      <TextInput
                        label="O3 Server URL"
                        tooltip="Optional OpenMRS 3 base URL override (blank uses saved OpenMRS 3 connection)."
                        value={inputs.cm18_base_url}
                        onChange={(e) => handleInputChange('cm18_base_url', e.target.value)}
                        placeholder="Blank = saved OpenMRS 3 URL"
                      />
                    </div>
                    <div className="grid grid-cols-1 md:grid-cols-3 gap-3 items-start">
                      <TextInput
                        label="SSH Host Override"
                        tooltip="Optional SSH host[:port] for deploying imnid-tabular-o3.js to O3 SPA (blank uses saved SSH vault)."
                        value={inputs.cm18_ssh_host}
                        onChange={(e) => handleInputChange('cm18_ssh_host', e.target.value)}
                        placeholder="Blank = saved SSH host"
                      />
                      <TextInput
                        label="SSH Username"
                        tooltip="Optional SSH username override for O3 SPA host."
                        value={inputs.cm18_ssh_user}
                        onChange={(e) => handleInputChange('cm18_ssh_user', e.target.value)}
                        placeholder="Blank = saved SSH user"
                      />
                      <TextInput
                        label="SSH Password"
                        type="password"
                        tooltip="Optional SSH password override for O3 SPA host (never saved to disk)."
                        value={inputs.cm18_ssh_password}
                        onChange={(e) => handleInputChange('cm18_ssh_password', e.target.value)}
                        placeholder="Blank = saved SSH password"
                      />
                    </div>
                  </div>
                </AdvancedOptionsPanel>
              </div>
            )}

            {/* CM-19: OpenMRS 3 Careforms Bundle Importer (Concepts + UUID-Safe Schemas) */}
            {selectedToolId === 'cm19_o3_careforms' && (
              <div className="space-y-4">
                <Alert variant="info">
                  First export all existing concepts from the target OpenMRS 3 server using <strong>CM-07 (JSON format recommended)</strong>.
                  Then provide that snapshot and your Careforms bundle folder (or ZIP). Existing hospital concepts are <strong>never modified</strong>;
                  renamed or reused concepts are automatically remapped by UUID inside copied form schemas (including expressions).
                </Alert>

                {/* 1. Snapshot & Bundle inputs */}
                <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 items-start">
                  <div className="p-3.5 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/40 space-y-2.5">
                    <FileDropzone
                      id="cm19_snapshot_upload"
                      label="CM-07 Server Concept Snapshot"
                      required
                      tooltip="Full concept export from the target OpenMRS 3 server generated by CM-07 (.json recommended to preserve answers & set flags; .csv also accepted)."
                      accept=".json,.csv"
                      filePath={inputs.cm19_snapshot_path}
                      uploading={uploadingField === 'cm19_snapshot_path'}
                      onFileSelect={(file) => handleFileUpload(file, 'cm19_snapshot_path')}
                      onRemove={() => handleInputChange('cm19_snapshot_path', '')}
                    />
                    <TextInput
                      label="Snapshot File Path"
                      tooltip="Optional server path to the CM-07 snapshot file instead of uploading."
                      value={inputs.cm19_snapshot_path}
                      onChange={(e) => handleInputChange('cm19_snapshot_path', e.target.value)}
                      placeholder="/data/exports/openmrs_all_concepts.json"
                    />
                  </div>

                  <div className="p-3.5 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/40 space-y-2.5">
                    <input
                      ref={cm19FolderInputRef}
                      id="cm19_bundle_folder_input"
                      data-testid="cm19-bundle-folder-input"
                      type="file"
                      webkitdirectory="true"
                      directory="true"
                      multiple
                      onChange={handleCm19FolderInputChange}
                      className="hidden"
                    />
                    <FileDropzone
                      id="cm19_bundle_upload"
                      label="Careforms Bundle (ZIP or Folder)"
                      required
                      tooltip="Upload a .zip archive, drag & drop a bundle folder, click Upload Folder..., or enter a server folder path containing both concept folders (concepts_import.json / concept_sets_import.json) and O3 Form Builder schema JSONs."
                      accept=".zip"
                      filePath={inputs.cm19_bundle_path}
                      uploading={uploadingField === 'cm19_bundle_path'}
                      onFileSelect={(file) => handleFileUpload(file, 'cm19_bundle_path')}
                      onFolderSelect={(folderName, files) =>
                        handleFolderUpload(folderName, files, 'cm19_bundle_path')
                      }
                      onRemove={() => {
                        handleInputChange('cm19_bundle_path', '');
                        setCm19ScanResult(null);
                        setCm19PublishForms([]);
                      }}
                    />
                    <div className="flex flex-col sm:flex-row sm:items-end gap-2">
                      <div className="flex-1">
                        <TextInput
                          label="Bundle Folder / ZIP Path"
                          tooltip="Local server folder path (e.g. /home/kbrom/Work/IMNID/Openmrs 03/IMNID Careforms) or uploaded folder / ZIP path."
                          value={inputs.cm19_bundle_path}
                          onChange={(e) => handleInputChange('cm19_bundle_path', e.target.value)}
                          placeholder="/home/kbrom/Work/IMNID/Openmrs 03/IMNID Careforms"
                        />
                      </div>
                      <Button
                        type="button"
                        variant="secondary"
                        size="sm"
                        disabled={uploadingField === 'cm19_bundle_path'}
                        loading={uploadingField === 'cm19_bundle_path'}
                        onClick={handleBrowseCm19Folder}
                        icon={<FolderOpen className="w-3.5 h-3.5" />}
                      >
                        Upload Folder...
                      </Button>
                      <Button
                        type="button"
                        variant="secondary"
                        size="sm"
                        loading={cm19Scanning}
                        disabled={!inputs.cm19_bundle_path?.trim()}
                        onClick={() => handleScanCm19Bundle()}
                        icon={<Search className="w-3.5 h-3.5" />}
                      >
                        Scan Bundle
                      </Button>
                    </div>
                  </div>
                </div>

                {/* 2. Existing Form Policy Checkboxes & Output Directory */}
                <div className="space-y-2.5">
                  <FieldLabel
                    label="When an existing form with the same name / UUID is found"
                    tooltip="Identical active forms are always skipped. Choose whether differing forms create a side-by-side duplicate, update the existing form in place, or are skipped."
                  />
                  <div className="grid grid-cols-1 md:grid-cols-3 gap-3 items-stretch">
                    <OptionCard
                      id="cm19-policy-duplicate"
                      title="Duplicate (Create copy)"
                      description="Keeps original untouched and creates '<Name> (IMNID)'"
                      checked={inputs.cm19_existing_form_policy === 'side_by_side'}
                      onChange={() => handleInputChange('cm19_existing_form_policy', 'side_by_side')}
                    />
                    <OptionCard
                      id="cm19-policy-update"
                      title="Update existing form"
                      description="Updates in place without duplicating (draft unless checked below)"
                      checked={inputs.cm19_existing_form_policy === 'update_draft'}
                      onChange={() => handleInputChange('cm19_existing_form_policy', 'update_draft')}
                    />
                    <OptionCard
                      id="cm19-policy-skip"
                      title="Skip existing form"
                      description="Leaves existing form untouched; saves rewritten JSON in ZIP"
                      checked={inputs.cm19_existing_form_policy === 'skip'}
                      onChange={() => handleInputChange('cm19_existing_form_policy', 'skip')}
                    />
                  </div>
                </div>

                <DirectoryPicker
                  label="Output Directory"
                  tooltip="Folder where import_plan.csv, uuid_map.csv, concept_rename_report.csv, rewritten_forms/, and the result ZIP are saved."
                  value={inputs.cm19_output_dir}
                  onChange={(val) => handleInputChange('cm19_output_dir', val)}
                  presetDirs={['/data/exports/openmrs3-careforms-import', '/data/exports']}
                />

                {/* 3. Selective Publish Checklist (unchecked by default — publish only if checked) */}
                <div className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/40 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2 pb-2.5 border-b border-slate-100 dark:border-slate-800">
                    <div className="flex items-center gap-2 flex-wrap">
                      <FieldLabel
                        label="Publish Forms Checklist"
                        tooltip="Just like 'Add to Observation Templates' in CM-13: only checked forms are published immediately. All unchecked forms are imported safely as unpublished drafts."
                      />
                      <span className="text-[11px] font-semibold px-2 py-0.5 rounded-full bg-violet-50 dark:bg-violet-950/50 border border-violet-200/80 dark:border-violet-800/60 text-violet-700 dark:text-violet-300">
                        {cm19PublishForms.length} / {cm19ScanResult?.forms?.length || 0} selected to publish
                      </span>
                    </div>
                    {cm19ScanResult?.forms?.length > 0 && (
                      <div className="flex flex-wrap items-center gap-2 text-xs">
                        <button
                          type="button"
                          onClick={() => setCm19PublishForms(cm19ScanResult.forms.map((f) => f.key))}
                          className="font-semibold text-teal-600 dark:text-teal-400 hover:underline cursor-pointer"
                        >
                          Select All
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            setCm19PublishForms(
                              cm19ScanResult.forms.filter((f) => f.category === 'maternal').map((f) => f.key)
                            )
                          }
                          className="font-semibold text-violet-600 dark:text-violet-400 hover:underline cursor-pointer"
                        >
                          Maternal Only
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            setCm19PublishForms(
                              cm19ScanResult.forms.filter((f) => f.category === 'neonatal').map((f) => f.key)
                            )
                          }
                          className="font-semibold text-sky-600 dark:text-sky-400 hover:underline cursor-pointer"
                        >
                          Neonatal Only
                        </button>
                        <button
                          type="button"
                          onClick={() => setCm19PublishForms([])}
                          className="font-semibold text-slate-500 hover:text-slate-800 dark:hover:text-slate-200 hover:underline cursor-pointer"
                        >
                          Clear All
                        </button>
                      </div>
                    )}
                  </div>

                  {cm19ScanResult?.forms?.length > 0 ? (
                    <>
                      <div className="flex flex-wrap gap-3 text-[11px] text-slate-500 dark:text-slate-400">
                        <span><strong>{cm19ScanResult.concepts_count}</strong> concept(s)</span>
                        <span><strong>{cm19ScanResult.sets_count}</strong> ConvSet(s)</span>
                        <span><strong>{cm19ScanResult.forms_count}</strong> form(s)</span>
                        {cm19ScanResult.placeholders_count > 0 && (
                          <span className="text-amber-600 dark:text-amber-400">
                            <strong>{cm19ScanResult.placeholders_count}</strong> broken placeholder(s) will be skipped
                          </span>
                        )}
                      </div>
                      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2 max-h-64 overflow-y-auto pr-1">
                        {cm19ScanResult.forms.map((fm) => {
                          const checked = cm19PublishForms.includes(fm.key);
                          return (
                            <label
                              key={fm.key}
                              className={`p-2.5 rounded-lg border text-xs cursor-pointer transition-all flex items-start gap-2.5 ${
                                checked
                                  ? 'bg-teal-50/70 dark:bg-teal-950/35 border-teal-500 text-slate-900 dark:text-slate-100 ring-1 ring-teal-500/30'
                                  : 'bg-slate-50/70 dark:bg-slate-850 border-slate-200 dark:border-slate-800 text-slate-700 dark:text-slate-300 hover:border-slate-300'
                              }`}
                            >
                              <input
                                type="checkbox"
                                checked={checked}
                                onChange={() => toggleCm19PublishForm(fm.key)}
                                className="mt-0.5 rounded border-slate-300 dark:border-slate-700 text-teal-600 focus:ring-teal-500 cursor-pointer"
                              />
                              <div className="min-w-0 flex-1">
                                <div className="font-semibold truncate">{fm.name}</div>
                                <div className="flex items-center gap-1.5 mt-0.5 text-[10px]">
                                  <span
                                    className={`uppercase font-bold px-1.5 py-0.5 rounded ${
                                      fm.category === 'neonatal'
                                        ? 'bg-sky-100 text-sky-700 dark:bg-sky-900/50 dark:text-sky-300'
                                        : fm.category === 'maternal'
                                        ? 'bg-rose-100 text-rose-700 dark:bg-rose-900/50 dark:text-rose-300'
                                        : 'bg-slate-200 text-slate-600 dark:bg-slate-800 dark:text-slate-300'
                                    }`}
                                  >
                                    {fm.category}
                                  </span>
                                  <span className="text-slate-400 truncate">
                                    {checked ? 'Will Publish' : 'Draft Only'}
                                  </span>
                                </div>
                              </div>
                            </label>
                          );
                        })}
                      </div>
                    </>
                  ) : (
                    <p className="text-xs text-slate-500 dark:text-slate-400">
                      Upload a Careforms ZIP or enter the bundle folder path and click <strong>Scan Bundle</strong> to pick which forms to publish.
                      If none are checked, all imported forms are saved safely as <strong>unpublished drafts</strong>.
                    </p>
                  )}
                </div>

                {/* 4. Advanced Encounter Type & Server Overrides */}
                <AdvancedOptionsPanel
                  title="Encounter Type & Server Overrides"
                  hint="Optional overrides for Maternal / Neonatal encounter types. Blank auto-matches 'Delivery Encounter' (Maternal) and 'NICU Encounter' (Neonatal) on the target server."
                  isModified={Boolean(
                    inputs.cm19_maternal_encounter_type ||
                      inputs.cm19_neonatal_encounter_type ||
                      inputs.cm19_base_url
                  )}
                  onReset={() => {
                    handleInputChange('cm19_maternal_encounter_type', '');
                    handleInputChange('cm19_neonatal_encounter_type', '');
                    handleInputChange('cm19_base_url', '');
                  }}
                  summaryChips={[
                    {
                      label: 'Maternal Enc',
                      value: inputs.cm19_maternal_encounter_type || 'Auto (Delivery Encounter)',
                      modified: Boolean(inputs.cm19_maternal_encounter_type),
                    },
                    {
                      label: 'Neonatal Enc',
                      value: inputs.cm19_neonatal_encounter_type || 'Auto (NICU Encounter)',
                      modified: Boolean(inputs.cm19_neonatal_encounter_type),
                    },
                  ]}
                >
                  <div className="grid grid-cols-1 md:grid-cols-3 gap-3 items-start">
                    <TextInput
                      label="Maternal Encounter Type"
                      tooltip="Name or UUID on the target OpenMRS 3 server for Maternal forms (blank auto-matches Delivery Encounter)."
                      value={inputs.cm19_maternal_encounter_type}
                      onChange={(e) => handleInputChange('cm19_maternal_encounter_type', e.target.value)}
                      placeholder="Delivery Encounter"
                    />
                    <TextInput
                      label="Neonatal Encounter Type"
                      tooltip="Name or UUID on the target OpenMRS 3 server for Neonatal forms (blank auto-matches NICU Encounter)."
                      value={inputs.cm19_neonatal_encounter_type}
                      onChange={(e) => handleInputChange('cm19_neonatal_encounter_type', e.target.value)}
                      placeholder="NICU Encounter"
                    />
                    <TextInput
                      label="OpenMRS 3 URL Override"
                      tooltip="Optional OpenMRS 3 base URL (blank uses Settings & Connections)."
                      value={inputs.cm19_base_url}
                      onChange={(e) => handleInputChange('cm19_base_url', e.target.value)}
                      placeholder="Use Settings Vault"
                    />
                  </div>
                </AdvancedOptionsPanel>
              </div>
            )}

            {/* CM-20: Update Existing O3 Form Schema (Rules Only — Zero Concept Changes) */}
            {selectedToolId === 'cm20_o3_form_update' && (
              <div className="space-y-4">
                <Alert variant="info">
                  Safely update existing OpenMRS 3 forms (for example, adding <strong>LNMP → GA / EDD</strong> auto-calculation,
                  validators, or skip logic to <em>Maternal History</em> or <em>NICU Admission Careform</em>) with{' '}
                  <strong>zero concept writes</strong> and an automatic backup of the previous schema saved inside the output ZIP.
                </Alert>

                <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 items-start">
                  <div className="p-3.5 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/40 space-y-2.5">
                    <FileDropzone
                      id="cm20_forms_upload"
                      label="Updated Form Schema (.json or .zip)"
                      required
                      tooltip="Upload a single updated Form Builder .json/.form.json file (e.g. Maternal History.json) or a .zip containing multiple updated schemas."
                      accept=".json,.zip"
                      filePath={inputs.cm20_forms_path}
                      uploading={uploadingField === 'cm20_forms_path'}
                      onFileSelect={(file) => handleFileUpload(file, 'cm20_forms_path')}
                      onRemove={() => {
                        handleInputChange('cm20_forms_path', '');
                        setCm20ScanResult(null);
                      }}
                    />
                    <div className="flex flex-col sm:flex-row sm:items-end gap-2">
                      <div className="flex-1">
                        <TextInput
                          label="Schema File / Folder / ZIP Path"
                          tooltip="Optional server path to an updated .json file, folder, or .zip archive."
                          value={inputs.cm20_forms_path}
                          onChange={(e) => handleInputChange('cm20_forms_path', e.target.value)}
                          placeholder="/data/uploads/Maternal History.json"
                        />
                      </div>
                      <Button
                        type="button"
                        variant="secondary"
                        size="sm"
                        loading={cm20Scanning}
                        disabled={!inputs.cm20_forms_path?.trim()}
                        onClick={() => handleScanCm20Forms()}
                        icon={<Search className="w-3.5 h-3.5" />}
                      >
                        Scan Schema(s)
                      </Button>
                    </div>
                  </div>

                  <div className="space-y-3">
                    <Select
                      label="Update Mode"
                      tooltip="Rules Only (Recommended) keeps the live form's structure, labels, answers, and concept UUIDs untouched and patches only calculate/validator/hide/readonly/disabled rules. Replace Schema replaces the entire schema JSON while preserving form UUID, name, encounterType, and published state."
                      value={inputs.cm20_update_mode}
                      onChange={(e) => handleInputChange('cm20_update_mode', e.target.value)}
                      options={[
                        { value: 'rules_only', label: 'Rules & Calculations Only (Recommended — keeps live concepts/layout)' },
                        { value: 'replace_schema', label: 'Replace Full JSON Schema (keeps form metadata & 0 concept writes)' },
                      ]}
                    />
                    <Select
                      label="Published State Policy"
                      tooltip="Preserves each form's current published/draft status by default so nothing changes unexpectedly."
                      value={inputs.cm20_publish_mode}
                      onChange={(e) => handleInputChange('cm20_publish_mode', e.target.value)}
                      options={[
                        { value: 'preserve', label: 'Preserve current published / draft status (Recommended)' },
                        { value: 'draft', label: 'Set updated form(s) to unpublished draft' },
                        { value: 'publish', label: 'Publish updated form(s) immediately' },
                      ]}
                    />
                    <DirectoryPicker
                      label="Backup & Report Directory"
                      tooltip="Folder where backups/<form>.backup.json, rules_diff.csv, update_report.csv, and the ZIP archive are saved."
                      value={inputs.cm20_output_dir}
                      onChange={(val) => handleInputChange('cm20_output_dir', val)}
                      presetDirs={['/data/exports/openmrs3-form-updates', '/data/exports']}
                    />
                  </div>
                </div>

                {cm20ScanResult?.forms?.length > 0 && (
                  <div className="p-3.5 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/40 space-y-2">
                    <div className="text-xs font-bold text-slate-800 dark:text-slate-100">
                      Detected Schema(s) to Match ({cm20ScanResult.forms_count})
                    </div>
                    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2">
                      {cm20ScanResult.forms.map((fm) => (
                        <div
                          key={fm.rel_path}
                          className="p-2.5 rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-850 text-xs space-y-1"
                        >
                          <div className="font-semibold text-slate-900 dark:text-slate-100 truncate">{fm.name}</div>
                          <div className="flex flex-wrap gap-2 text-[10px] text-slate-500 dark:text-slate-400">
                            <span>{fm.questions} Qs</span>
                            <span>{fm.calculate} calc</span>
                            <span>{fm.validators} validators</span>
                            <span>{fm.hide} hide</span>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                <AdvancedOptionsPanel
                  title="Target Form & Rule Sync Options"
                  hint="Optional override if the live form has a renamed title (e.g. 'MCH Maternal History'), or enable clearing rules removed from your file."
                  isModified={Boolean(
                    inputs.cm20_target_form_override ||
                      inputs.cm20_clear_removed_rules ||
                      inputs.cm20_base_url
                  )}
                  onReset={() => {
                    handleInputChange('cm20_target_form_override', '');
                    handleInputChange('cm20_clear_removed_rules', false);
                    handleInputChange('cm20_base_url', '');
                  }}
                  summaryChips={[
                    {
                      label: 'Target Override',
                      value: inputs.cm20_target_form_override || 'Auto-match by UUID / Name',
                      modified: Boolean(inputs.cm20_target_form_override),
                    },
                    {
                      label: 'Clear Removed',
                      value: inputs.cm20_clear_removed_rules ? 'Yes' : 'No (Keep)',
                      modified: Boolean(inputs.cm20_clear_removed_rules),
                    },
                  ]}
                >
                  <div className="space-y-3">
                    <OptionCard
                      id="cm20-clear-removed"
                      title="Clear rules omitted from uploaded JSON"
                      tooltip="Unchecked (recommended): only adds/updates rules present in the uploaded file. Checked: also removes existing calculate/validator/hide rules if missing from the uploaded file."
                      disabled={inputs.cm20_update_mode !== 'rules_only'}
                      checked={Boolean(inputs.cm20_clear_removed_rules)}
                      onChange={(e) => handleInputChange('cm20_clear_removed_rules', e.target.checked)}
                    />
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-3 items-start">
                      <TextInput
                        label="Target Form Name or UUID (Single Form)"
                        tooltip="Use when uploading one .json file whose name differs from the live server form (e.g. 'MCH Maternal History')."
                        value={inputs.cm20_target_form_override}
                        onChange={(e) => handleInputChange('cm20_target_form_override', e.target.value)}
                        placeholder="Blank = auto-match UUID or name"
                      />
                      <TextInput
                        label="OpenMRS 3 URL Override"
                        tooltip="Optional OpenMRS 3 base URL (blank uses Settings & Connections)."
                        value={inputs.cm20_base_url}
                        onChange={(e) => handleInputChange('cm20_base_url', e.target.value)}
                        placeholder="Use Settings Vault"
                      />
                    </div>
                  </div>
                </AdvancedOptionsPanel>
              </div>
            )}

            <RunSummaryBar
              items={[
                { label: 'Tool', value: currentTool.code || currentTool.name },
                ...(selectedToolId === 'cm06_gen_schemas'
                  ? [
                      { label: 'Program', value: inputs.cm06_program_name || 'Select program' },
                      { label: 'Data Dict', value: inputs.cm06_use_dictionary ? 'Enabled' : 'Disabled' },
                      { label: 'Output', value: inputs.cm06_output_dir },
                      ...(inputs.cm06_encounter_type ? [{ label: 'Encounter UUID', value: 'Custom', tone: 'warning' }] : []),
                    ]
                  : selectedToolId === 'cm08_enhanced_gen'
                  ? [
                      { label: 'Program', value: inputs.cm08_program_name || 'Select program' },
                      { label: 'Data Dict', value: inputs.cm08_use_dictionary ? 'Enabled' : 'Disabled' },
                      { label: 'Output', value: inputs.cm08_output_dir },
                      ...(inputs.cm08_encounter_type ? [{ label: 'Encounter UUID', value: 'Custom', tone: 'warning' }] : []),
                    ]
                  : selectedToolId === 'cm18_o3_tabular'
                  ? [
                      { label: 'Scope', value: inputs.cm18_config_only ? 'Form + Live Table Only' : 'Full Import' },
                      { label: 'Publish', value: inputs.cm18_publish_form ? 'Auto-Publish' : 'Draft' },
                      { label: 'Live Table SPA', value: inputs.cm18_deploy_spa_ssh ? `SSH (${inputs.cm18_deployment_type})` : 'ZIP Only' },
                    ]
                  : selectedToolId === 'cm19_o3_careforms'
                  ? [
                      { label: 'Form Policy', value: inputs.cm19_existing_form_policy === 'side_by_side' ? 'Side-by-Side Copy' : inputs.cm19_existing_form_policy === 'update_draft' ? 'Update Existing' : 'Skip Existing' },
                      { label: 'Publish', value: cm19PublishForms.length > 0 ? `${cm19PublishForms.length} Selected` : 'All Draft' },
                      { label: 'Snapshot', value: inputs.cm19_snapshot_path ? inputs.cm19_snapshot_path.split('/').pop() : 'Required', tone: inputs.cm19_snapshot_path ? undefined : 'warning' },
                    ]
                  : selectedToolId === 'cm20_o3_form_update'
                  ? [
                      { label: 'Mode', value: inputs.cm20_update_mode === 'rules_only' ? 'Rules Only' : 'Replace Schema' },
                      { label: 'Publish', value: inputs.cm20_publish_mode === 'preserve' ? 'Preserve Current' : inputs.cm20_publish_mode === 'publish' ? 'Publish' : 'Draft' },
                      { label: 'Concepts', value: '0 Writes (Safe)' },
                    ]
                  : []),
              ]}
            />

            <div className="flex flex-wrap items-center justify-center gap-3 pt-3 border-t border-slate-100 dark:border-slate-800">
              {selectedToolId !== 'cm01_bahmni' && (
                <Button
                  variant="secondary"
                  icon={<RotateCcw className="w-4 h-4 mr-1.5 text-amber-500" />}
                  loading={isStreaming}
                  disabled={isViewer}
                  onClick={() => handleRunTool(true)}
                >
                  Dry-Run Simulation
                </Button>
              )}
              <Button
                variant="primary"
                icon={<Play className="w-4 h-4 mr-1.5" />}
                loading={isStreaming}
                disabled={isViewer}
                onClick={() => handleRunTool(false)}
              >
                Execute {currentTool.name}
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
          title="Operation Execution Log"
        />
      </div>

      <ConfirmDialog
        open={showConfirm}
        targetSystem="openmrs"
        title={`Execute ${currentTool.name}?`}
        message="This will execute real write operations on OpenMRS 3.x server. Are you sure you want to proceed?"
        confirmText="Confirm & Run"
        onConfirm={() => executeActiveTool(false)}
        onCancel={() => setShowConfirm(false)}
      />
    </div>
  );
};

export default Openmrs3xToolsPage;
