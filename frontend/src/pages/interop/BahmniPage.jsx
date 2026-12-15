import React, { useState, useEffect } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  Download,
  Shuffle,
  Upload,
  RefreshCw,
  RotateCw,
  CheckCircle2,
  Info,
  FileCheck,
  Clock,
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
  DateInput,
  TextInput,
  OptionCard,
  RunSummaryBar,
  JobPanel,
  ConfirmDialog,
  Alert,
  FieldLabel,
  FormSection,
} from '../../ui';
import { useAuth } from '../../context/AuthContext';
import { useToast } from '../../ui/ToastProvider';
import { useInteropJob } from './useInteropJob';
import { useVisitTypes } from './useVisitTypes';
import DirectoryPicker from './DirectoryPicker';
import FileUploadField from './FileUploadField';
import Dhis2TargetSelector from './Dhis2TargetSelector';
import NeonatalTargetSelector, {
  canUseNeonatalNidTarget,
  classifyVisitTypesProgram,
} from './NeonatalTargetSelector';
import TrackerEngineOptionsPanel from './TrackerEngineOptionsPanel';
import SearchableFacilitySelect from './SearchableFacilitySelect';
import MultiVisitTypeSelect from './MultiVisitTypeSelect';

const SUB_TABS = [
  { id: 'export', label: '1. Export EMR Data', icon: Download },
  { id: 'transform', label: '2. Transform to DHIS2', icon: Shuffle },
  { id: 'import', label: '3. Import to DHIS2', icon: Upload },
  { id: 'sync', label: '4. Full Sync Pipeline', icon: RotateCw },
];

/**
 * Bahmni / OpenMRS 2.x Interoperability Page
 * Standard 4-step workflow (Export, Transform, Import, Sync) with vault credentials and direct file upload capability.
 */
const BahmniPage = () => {
  const { isViewer, authHeader } = useAuth();
  const { showToast } = useToast();
  const {
    facilities,
    vaultConns,
    activeJobId,
    jobState,
    liveLogs,
    isStreaming,
    cancelActiveJob,
    executeApiJob,
    resetJob,
  } = useInteropJob({
    autoAttachModules: [
      'interop_bahmni',
      'interop_bahmni_export',
      'interop_bahmni_transform',
      'interop_bahmni_import',
      'interop_bahmni_scheduled',
    ],
  });

  const { visitTypes, loadingVisitTypes, visitTypeMsg, handleLoadVisitTypes } = useVisitTypes('bahmni');

  const [searchParams, setSearchParams] = useSearchParams();
  const validSteps = new Set(SUB_TABS.map((s) => s.id));
  const initialStep = validSteps.has(searchParams.get('step')) ? searchParams.get('step') : 'export';
  const [subTab, setSubTabState] = useState(initialStep);

  const setSubTab = (nextStep) => {
    setSubTabState(nextStep);
    const next = new URLSearchParams(searchParams);
    if (nextStep === 'export') next.delete('step');
    else next.set('step', nextStep);
    setSearchParams(next, { replace: true });
  };
  const [importTarget, setImportTarget] = useState(null);
  const [syncTarget, setSyncTarget] = useState(null);
  const [showCredsOverride, setShowCredsOverride] = useState(false);
  const [showAdvancedOptions, setShowAdvancedOptions] = useState(false);
  const [showConfirm, setShowConfirm] = useState(false);
  const [confirmPayload, setConfirmPayload] = useState(null);
  const [transformMappingMode, setTransformMappingMode] = useState('system'); // 'system' | 'upload'
  const [syncMappingMode, setSyncMappingMode] = useState('system'); // 'system' | 'upload'
  const [verifyingSysMappings, setVerifyingSysMappings] = useState(false);
  const [sysMappingStats, setSysMappingStats] = useState(null);
  const [sysMappingError, setSysMappingError] = useState(null);

  const handleVerifySystemMappings = async () => {
    setVerifyingSysMappings(true);
    setSysMappingError(null);
    try {
      const res = await fetch('/api/v1/interop/bahmni/verify-mappings', { headers: authHeader() });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || 'Failed to verify Bahmni system mapping files');
      }
      setSysMappingStats(data);
    } catch (err) {
      setSysMappingError(err.message);
    } finally {
      setVerifyingSysMappings(false);
    }
  };

  // Forms
  const [exportForm, setExportForm] = useState({
    emr_base_url: '',
    emr_username: '',
    emr_password: '',
    facility_name: 'Adama Teaching Hospital',
    facility_code: 'ADMT',
    visit_type_name: 'Delivery',
    visit_type_names: ['Delivery'],
    start_date: '2026-01-01',
    end_date: new Date().toISOString().split('T')[0],
    output_dir: '/data/exports',
    filename: 'openmrs_export',
    output_format: 'both',
  });

  const [transformForm, setTransformForm] = useState({
    input_csv: '/data/exports/openmrs_export.fhir.json',
    mapping_file: '',
    dictionary_file: '',
    value_mapping_file: '',
    output_dir: '/data/exports',
    filename: 'dhis2_tracker_import',
    output_format: 'both',
  });

  const [importForm, setImportForm] = useState({
    input_csv: '/data/exports/dhis2_tracker_import.dhis2.json',
    dry_run: true,
    use_tracker_api: true,
    batch_size: 50,
    atomic_mode: 'OBJECT',
  });

  const [syncForm, setSyncForm] = useState({
    facility_name: 'Adama Teaching Hospital',
    facility_code: 'ADMT',
    visit_type_name: 'Delivery',
    visit_type_names: ['Delivery'],
    start_date: '2026-01-01',
    end_date: new Date().toISOString().split('T')[0],
    mapping_path: '',
    dict_path: '',
    value_mapping_path: '',
    export_filename: 'openmrs_export.csv',
    transform_filename: 'dhis2_tracker_import.csv',
    use_tracker_api: true,
    batch_size: 50,
    atomic_mode: 'OBJECT',
    incremental: false,
    emit_fhir_bundle: true,
    push_fhir_shr: false,
    neonatal_target: 'ncf',
  });

  // Sync default facility to user's permitted facilities when facility-scoped RBAC applies
  useEffect(() => {
    if (!facilities || facilities.length === 0) return;
    setExportForm((prev) =>
      facilities.some((f) => f.name === prev.facility_name)
        ? prev
        : { ...prev, facility_name: facilities[0].name, facility_code: facilities[0].code || '' }
    );
    setSyncForm((prev) =>
      facilities.some((f) => f.name === prev.facility_name)
        ? prev
        : { ...prev, facility_name: facilities[0].name, facility_code: facilities[0].code || '' }
    );
  }, [facilities]);

  const exportDateInvalid = Boolean(exportForm.start_date && exportForm.end_date && exportForm.start_date > exportForm.end_date);
  const syncDateInvalid = Boolean(syncForm.start_date && syncForm.end_date && syncForm.start_date > syncForm.end_date);
  const exportVisitProgram = classifyVisitTypesProgram(exportForm.visit_type_name, exportForm.visit_type_names);
  const syncVisitProgram = classifyVisitTypesProgram(syncForm.visit_type_name, syncForm.visit_type_names);
  const exportVisitInvalid = (exportForm.visit_type_names || []).length === 0 || exportVisitProgram === 'mixed';
  const syncVisitInvalid = (syncForm.visit_type_names || []).length === 0 || syncVisitProgram === 'mixed';
  const shrConfigured = Boolean(vaultConns.fhir_shr?.base_url || vaultConns.fhir_shr?.effective_url || vaultConns.fhir_shr?.configured_url);

  // Quick Date Range Presets
  const applyDatePreset = (preset, formType = 'export') => {
    const today = new Date();
    const pad = (n) => String(n).padStart(2, '0');
    const fmt = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;

    let start = '';
    let end = '';

    if (preset === 'last30') {
      const d = new Date();
      d.setDate(d.getDate() - 30);
      start = fmt(d);
      end = fmt(today);
    } else if (preset === 'month') {
      const d = new Date(today.getFullYear(), today.getMonth(), 1);
      start = fmt(d);
      end = fmt(today);
    } else if (preset === 'year') {
      const d = new Date(today.getFullYear(), 0, 1);
      start = fmt(d);
      end = fmt(today);
    }

    if (formType === 'export') {
      setExportForm((prev) => ({ ...prev, start_date: start, end_date: end }));
    } else if (formType === 'sync') {
      setSyncForm((prev) => ({ ...prev, start_date: start, end_date: end }));
    }
  };

  const handleExport = () => {
    if (exportDateInvalid) {
      showToast('End date must be the same as or later than the start date.', 'error');
      return;
    }
    if ((exportForm.visit_type_names || []).length === 0) {
      showToast('Please select at least one Visit Type.', 'error');
      return;
    }
    if (exportVisitProgram === 'mixed') {
      showToast('Cannot mix Maternal and Neonatal visit types in a single export.', 'error');
      return;
    }
    executeApiJob('/api/v1/interop/bahmni/export', {
      ...exportForm,
      visit_type_name: (exportForm.visit_type_names || []).join(', '),
      visit_type_names: exportForm.visit_type_names,
    });
  };

  const handleTransform = () => {
    const payload =
      transformMappingMode === 'system'
        ? {
            input_csv: transformForm.input_csv,
            output_dir: transformForm.output_dir,
            filename: transformForm.filename,
            output_format: transformForm.output_format,
            mapping_mode: 'system',
          }
        : {
            ...transformForm,
            mapping_mode: 'upload',
          };
    executeApiJob('/api/v1/interop/bahmni/transform', payload);
  };

  const handleImportSubmit = (dryRun = false) => {
    if (!importTarget) {
      showToast('Please select a DHIS2 destination instance (Online or Offline)', 'error');
      return;
    }
    if (dryRun) {
      executeApiJob('/api/v1/interop/bahmni/import', { ...importForm, dry_run: true, target: importTarget });
    } else {
      setConfirmPayload({
        endpoint: '/api/v1/interop/bahmni/import',
        payload: { ...importForm, dry_run: false, target: importTarget },
        message: `This will commit imported records from "${importForm.input_csv}" directly into ${
          importTarget === 'online' ? 'Online DHIS2 (Central)' : 'Offline DHIS2 (Local)'
        }. Are you sure?`,
      });
      setShowConfirm(true);
    }
  };

  const handleSyncSubmit = (dryRun = false) => {
    if (!syncTarget) {
      showToast('Please select a DHIS2 destination instance (Online or Offline)', 'error');
      return;
    }
    if (syncDateInvalid) {
      showToast('End date must be the same as or later than the start date.', 'error');
      return;
    }
    if ((syncForm.visit_type_names || []).length === 0) {
      showToast('Please select at least one Visit Type.', 'error');
      return;
    }
    if (syncVisitProgram === 'mixed') {
      showToast('Cannot mix Maternal and Neonatal visit types in a single sync run.', 'error');
      return;
    }
    const eligibleNid = canUseNeonatalNidTarget({
      facilities,
      facilityCode: syncForm.facility_code,
      facilityName: syncForm.facility_name,
      visitTypeName: syncForm.visit_type_name,
      visitTypeNames: syncForm.visit_type_names,
    });
    const effectiveNeonatalTarget = eligibleNid && syncForm.neonatal_target === 'nid' ? 'nid' : 'ncf';
    const baseSyncPayload =
      syncMappingMode === 'system'
        ? {
            ...syncForm,
            visit_type_name: (syncForm.visit_type_names || []).join(', '),
            visit_type_names: syncForm.visit_type_names,
            neonatal_target: effectiveNeonatalTarget,
            mapping_path: undefined,
            dict_path: undefined,
            value_mapping_path: undefined,
            mapping_mode: 'system',
          }
        : {
            ...syncForm,
            visit_type_name: (syncForm.visit_type_names || []).join(', '),
            visit_type_names: syncForm.visit_type_names,
            neonatal_target: effectiveNeonatalTarget,
            mapping_mode: 'upload',
          };
    if (dryRun) {
      executeApiJob('/api/v1/interop/bahmni/sync', {
        ...baseSyncPayload,
        target: syncTarget,
        dry_run: true,
      });
    } else {
      const targetLabel = syncTarget === 'online' ? 'Online DHIS2 (Central)' : 'Offline DHIS2 (Local)';
      setConfirmPayload({
        endpoint: '/api/v1/interop/bahmni/sync',
        payload: { ...baseSyncPayload, target: syncTarget, dry_run: false },
        message:
          effectiveNeonatalTarget === 'nid'
            ? `This will execute the merged EMR to NID pipeline (Bahmni -> NCF, then NCF -> NID) directly into ${targetLabel}. Are you sure?`
            : `This will execute the full end-to-end sync pipeline from Bahmni directly into ${targetLabel}. Are you sure?`,
      });
      setShowConfirm(true);
    }
  };

  const renderMappingModeSection = (mode, setMode, uploadFields) => (
    <div className="p-3.5 bg-slate-50 dark:bg-slate-850/60 border border-slate-200 dark:border-slate-800 rounded-xl space-y-3">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
        <span className="text-xs font-bold text-slate-800 dark:text-slate-200">
          Mapping Configuration
        </span>
        <div className="inline-flex rounded-lg p-0.5 bg-slate-200/70 dark:bg-slate-800 border border-slate-300/60 dark:border-slate-700 text-xs font-semibold">
          <button
            type="button"
            onClick={() => setMode('system')}
            className={`px-3 py-1.5 rounded-md transition-all ${
              mode === 'system'
                ? 'bg-white dark:bg-slate-900 text-teal-700 dark:text-teal-300 shadow-xs'
                : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
            }`}
          >
            Use System Mapping
          </button>
          <button
            type="button"
            onClick={() => setMode('upload')}
            className={`px-3 py-1.5 rounded-md transition-all ${
              mode === 'upload'
                ? 'bg-white dark:bg-slate-900 text-teal-700 dark:text-teal-300 shadow-xs'
                : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
            }`}
          >
            Upload Own Mapping Files
          </button>
        </div>
      </div>

      {mode === 'system' ? (
        <div className="space-y-2.5">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 p-3 bg-slate-50/90 dark:bg-slate-850/80 border border-slate-200 dark:border-slate-800 border-l-[3px] border-l-teal-500 rounded-lg text-xs">
            <div className="flex items-start gap-2 text-slate-800 dark:text-slate-200">
              <Info className="w-4 h-4 text-teal-600 dark:text-teal-400 shrink-0 mt-0.5" />
              <div>
                <p className="font-semibold">Using built-in IMNID Bahmni System Mapping</p>
                <p className="text-[11px] text-slate-600 dark:text-slate-400 mt-0.5">
                  Automatically handles Maternal &amp; Neonatal forms, values with <code>.</code> / <code>..</code>,
                  concepts with <code>?</code> / <code>??</code>, and forms with <code>form</code> / <code>form form</code> suffixes.
                </p>
              </div>
            </div>
            <Button
              variant="outline"
              size="sm"
              icon={<FileCheck className="w-3.5 h-3.5 text-teal-600 dark:text-teal-400" />}
              loading={verifyingSysMappings}
              onClick={handleVerifySystemMappings}
              className="shrink-0"
            >
              Verify Mapping
            </Button>
          </div>

          {sysMappingError && (
            <Alert variant="danger" description={sysMappingError} />
          )}

          {sysMappingStats && (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-[11px] p-2.5 bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 rounded-lg">
              <div className="flex items-center gap-1.5 text-slate-700 dark:text-slate-300">
                <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500 shrink-0" />
                <span>
                  Maternal: <strong>{sysMappingStats.maternal_mapping?.rows}</strong> fields,{' '}
                  <strong>{sysMappingStats.maternal_value_mapping?.rows}</strong> value rules
                </span>
              </div>
              <div className="flex items-center gap-1.5 text-slate-700 dark:text-slate-300">
                <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500 shrink-0" />
                <span>
                  Neonatal: <strong>{sysMappingStats.neonatal_mapping?.rows}</strong> fields,{' '}
                  <strong>{sysMappingStats.neonatal_value_mapping?.rows}</strong> value rules
                </span>
              </div>
            </div>
          )}
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 items-start pt-1">{uploadFields}</div>
      )}
    </div>
  );

  return (
    <div className="space-y-6 w-full">
      <PageHeader
        title="Bahmni EMR ⟷ DHIS2 Tracker"
        subtitle="Extract Bahmni EMR encounters, apply system/custom mappings, dry-run validate, or execute full Tracker sync."
        breadcrumbs={[
          { label: 'Interoperability', href: '/interop' },
          { label: 'Bahmni Pipeline' },
        ]}
        actions={
          <Link
            to="/interop/scheduler?system=bahmni"
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg border border-teal-200 dark:border-teal-800 bg-teal-50/70 dark:bg-teal-950/40 text-teal-700 dark:text-teal-300 hover:bg-teal-100 dark:hover:bg-teal-900/50 transition-colors"
          >
            <Clock className="w-3.5 h-3.5" />
            Schedule Sync
          </Link>
        }
      />

      {/* Visual Pipeline Stepper */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2.5 p-1.5 bg-slate-200/55 dark:bg-slate-900/70 rounded-2xl border border-slate-200/80 dark:border-slate-800">
        {SUB_TABS.map((sub, idx) => {
          const Icon = sub.icon;
          const isSelected = subTab === sub.id;
          return (
            <button
              type="button"
              key={sub.id}
              aria-pressed={isSelected}
              onClick={() => setSubTab(sub.id)}
              className={`group flex items-center gap-3 py-2.5 px-3.5 rounded-xl text-left text-xs sm:text-sm font-bold transition-all duration-150 cursor-pointer ${
                isSelected
                  ? 'bg-white dark:bg-[#0e1525] text-teal-800 dark:text-teal-300 shadow-card border border-teal-200/80 dark:border-teal-700/60 ring-2 ring-teal-500/15'
                  : 'text-slate-600 dark:text-slate-400 border border-transparent hover:text-slate-900 dark:hover:text-white hover:bg-white/70 dark:hover:bg-slate-800/60'
              }`}
            >
              <span
                className={`w-7 h-7 rounded-lg flex items-center justify-center text-xs font-extrabold shrink-0 transition-all ${
                  isSelected
                    ? 'bg-gradient-to-b from-teal-500 to-teal-600 text-white shadow-xs'
                    : 'bg-white/80 dark:bg-slate-800 text-slate-500 dark:text-slate-400 border border-slate-200/80 dark:border-slate-700'
                }`}
              >
                {idx + 1}
              </span>
              <span className="flex items-center gap-2 min-w-0 truncate">
                <Icon className={`w-4 h-4 shrink-0 ${isSelected ? 'text-teal-600 dark:text-teal-400' : 'text-slate-400 group-hover:text-slate-600 dark:group-hover:text-slate-300'}`} />
                <span className="truncate">{sub.label}</span>
              </span>
            </button>
          );
        })}
      </div>

      {/* Split-Pane Layout on XL Screens when a Job is Active/Streaming */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-6 items-start">
        <div className={activeJobId || liveLogs.length > 0 ? 'xl:col-span-7 min-w-0 space-y-6' : 'xl:col-span-12 min-w-0 space-y-6'}>
      {/* 1. Export */}
      {subTab === 'export' && (
        <Card>
          <CardHeader>
            <CardTitle>Part 1: Export EMR Data (Bahmni / OpenMRS 2.x)</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="p-3 bg-slate-50 dark:bg-slate-850 border border-slate-200 dark:border-slate-800 rounded-xl flex items-center justify-between text-xs">
              <div className="flex items-center gap-2.5">
                <div className="w-2.5 h-2.5 rounded-full bg-emerald-500 animate-pulse"></div>
                <div>
                  <span className="font-semibold text-slate-800 dark:text-slate-200">Saved Bahmni Connection:</span>
                  <span className="text-slate-600 dark:text-slate-400 font-mono ml-1.5">
                    {vaultConns.bahmni?.base_url || 'http://localhost/openmrs'} ({vaultConns.bahmni?.username || 'admin'})
                  </span>
                </div>
              </div>
              <button
                type="button"
                onClick={() => {
                  if (showCredsOverride) {
                    setExportForm((prev) => ({ ...prev, emr_base_url: '', emr_username: '', emr_password: '' }));
                  }
                  setShowCredsOverride(!showCredsOverride);
                }}
                className="text-[11px] font-bold text-teal-600 dark:text-teal-400 hover:underline"
              >
                {showCredsOverride ? 'Use Vault Default' : 'Override Credentials'}
              </button>
            </div>

            {showCredsOverride && (
              <div className="grid grid-cols-1 md:grid-cols-3 gap-3 p-3 bg-slate-50/90 dark:bg-slate-850/80 border border-slate-200 dark:border-slate-800 border-l-[3px] border-l-amber-500 rounded-xl text-xs">
                <TextInput
                  label="Server URL"
                  value={exportForm.emr_base_url}
                  onChange={(e) => setExportForm({ ...exportForm, emr_base_url: e.target.value })}
                  placeholder={vaultConns.bahmni?.base_url || 'http://localhost/openmrs'}
                />
                <TextInput
                  label="Username"
                  value={exportForm.emr_username}
                  onChange={(e) => setExportForm({ ...exportForm, emr_username: e.target.value })}
                  placeholder="admin"
                />
                <TextInput
                  label="Password"
                  type="password"
                  value={exportForm.emr_password}
                  onChange={(e) => setExportForm({ ...exportForm, emr_password: e.target.value })}
                  placeholder="••••••••"
                />
              </div>
            )}

            {visitTypeMsg && (
              <Alert
                variant={visitTypeMsg.type === 'success' ? 'success' : visitTypeMsg.type === 'warning' ? 'warning' : 'danger'}
                description={visitTypeMsg.text}
              />
            )}

            <FormSection
              step="1"
              title="Facility, Visit & Date Range"
              action={
                <>
                  <span className="text-slate-400 text-[11px]">Presets:</span>
                  {[
                    { key: 'all', label: 'All Time' },
                    { key: 'last30', label: 'Last 30 Days' },
                    { key: 'month', label: 'This Month' },
                    { key: 'year', label: 'This Year' },
                  ].map((p) => (
                    <button
                      key={p.key}
                      type="button"
                      onClick={() => applyDatePreset(p.key, 'export')}
                      className="px-2 py-0.5 rounded text-[11px] font-medium bg-white dark:bg-slate-800 hover:bg-slate-200 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300 border border-slate-200/80 dark:border-slate-700 transition-colors cursor-pointer"
                    >
                      {p.label}
                    </button>
                  ))}
                </>
              }
            >
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-start">
                <SearchableFacilitySelect
                  label="Target Facility"
                  tooltip="Choose the facility whose Bahmni clinical records you want to export."
                  value={exportForm.facility_name}
                  facilities={facilities}
                  onSelect={(fac) =>
                    setExportForm({
                      ...exportForm,
                      facility_name: fac.name,
                      facility_code: fac.code || '',
                    })
                  }
                />

                <div className="space-y-1.5">
                  <div className="flex justify-between items-center gap-2 min-h-[20px]">
                    <FieldLabel
                      htmlFor="bahmni-visit-type-select"
                      label="Visit Type"
                      tooltip="Select one or more Bahmni visit types. Patients appearing in multiple selected visit types are merged into one record with all forms combined."
                    />
                    <button
                      type="button"
                      onClick={() =>
                        handleLoadVisitTypes(
                          'bahmni',
                          showCredsOverride
                            ? {
                                url: exportForm.emr_base_url,
                                username: exportForm.emr_username,
                                password: exportForm.emr_password,
                              }
                            : null
                        )
                      }
                      disabled={loadingVisitTypes}
                      className="text-[11px] font-bold text-teal-600 dark:text-teal-400 hover:underline flex items-center gap-1 shrink-0 cursor-pointer"
                    >
                      <RefreshCw className={`w-3 h-3 ${loadingVisitTypes ? 'animate-spin' : ''}`} />
                      Reload from EMR
                    </button>
                  </div>
                  <MultiVisitTypeSelect
                    id="bahmni-visit-type-select"
                    ariaLabel="Visit Type"
                    value={exportForm.visit_type_names}
                    onChange={(nextList) =>
                      setExportForm({
                        ...exportForm,
                        visit_type_names: nextList,
                        visit_type_name: nextList.join(', '),
                      })
                    }
                    options={visitTypes.map((vt) => ({ value: vt.name, label: vt.name }))}
                  />
                </div>

                <DateInput
                  label="Start Date"
                  value={exportForm.start_date}
                  onChange={(e) => setExportForm({ ...exportForm, start_date: e.target.value })}
                />
                <DateInput
                  label="End Date"
                  value={exportForm.end_date}
                  onChange={(e) => setExportForm({ ...exportForm, end_date: e.target.value })}
                />
              </div>
              {exportDateInvalid && (
                <Alert variant="danger" description="End date must be the same as or later than the start date." />
              )}
            </FormSection>

            <FormSection step="2" title="Output Destination & Format">
              <div className="grid grid-cols-1 md:grid-cols-3 gap-4 items-start">
                <DirectoryPicker
                  label="Output Directory"
                  tooltip="Folder where exported Bahmni patient files will be saved."
                  value={exportForm.output_dir}
                  onChange={(dir) => setExportForm({ ...exportForm, output_dir: dir })}
                />
                <TextInput
                  label="Output File Base Name"
                  tooltip="Base filename for the exported files (without extension)."
                  value={exportForm.filename}
                  onChange={(e) => setExportForm({ ...exportForm, filename: e.target.value })}
                />
                <Select
                  label="Output Format"
                  tooltip="Choose HL7 FHIR R4 JSON, CSV, or both (recommended for offline LAN sharing)."
                  value={exportForm.output_format}
                  onChange={(e) => setExportForm({ ...exportForm, output_format: e.target.value })}
                  options={[
                    { value: 'both', label: 'HL7 FHIR R4 Transaction Bundle (.fhir.json) + Companion CSV (Recommended)' },
                    { value: 'fhir_json', label: 'HL7 FHIR R4 Transaction Bundle (.fhir.json) Only' },
                    { value: 'fhir_ndjson', label: 'HL7 FHIR R4 Bulk Data NDJSON Package (.fhir.ndjson.zip)' },
                    { value: 'csv', label: 'CSV Only (Legacy)' },
                  ]}
                />
              </div>
            </FormSection>

            <div className="flex items-center justify-center gap-3 pt-3 border-t border-slate-100 dark:border-slate-800">
              <Button
                variant="primary"
                icon={<Download className="w-4 h-4 mr-1.5" />}
                loading={isStreaming}
                disabled={isViewer || exportDateInvalid || exportVisitInvalid}
                onClick={handleExport}
              >
                Export Bahmni Encounters
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      {/* 2. Transform */}
      {subTab === 'transform' && (
        <Card>
          <CardHeader>
            <CardTitle>Part 2: Transform EMR Data to DHIS2 Tracker Format</CardTitle>
          </CardHeader>
          <CardContent className="space-y-5">
            <FormSection step="1" title="Source, Output & Format">
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-start">
                <FileUploadField
                  label="Exported EMR File"
                  tooltip="Exported HL7 FHIR R4 Bundle (.json) or CSV data from Part 1."
                  value={transformForm.input_csv}
                  onChange={(val) => setTransformForm({ ...transformForm, input_csv: val })}
                  placeholder="/data/exports/openmrs_export.fhir.json"
                  accept=".json,.csv"
                />
                <DirectoryPicker
                  label="Output Directory"
                  tooltip="Folder where transformed DHIS2 files will be written."
                  value={transformForm.output_dir}
                  onChange={(dir) => setTransformForm({ ...transformForm, output_dir: dir })}
                />
                <TextInput
                  label="Output Filename"
                  tooltip="Base filename used for generated transformed files (without file extension)."
                  value={transformForm.filename}
                  onChange={(e) => setTransformForm({ ...transformForm, filename: e.target.value })}
                />
                <Select
                  label="Output Format"
                  tooltip="Choose whether to save DHIS2 Tracker JSON, companion CSV, or both formats."
                  value={transformForm.output_format}
                  onChange={(e) => setTransformForm({ ...transformForm, output_format: e.target.value })}
                  options={[
                    { value: 'both', label: 'DHIS2 Tracker JSON (.dhis2.json) + Companion CSV (Recommended)' },
                    { value: 'dhis2_json', label: 'DHIS2 Tracker JSON (.dhis2.json) Only' },
                    { value: 'csv', label: 'CSV Only (Legacy)' },
                  ]}
                />
              </div>
            </FormSection>

            <FormSection step="2" title="Mapping Mode & Overrides">
              {renderMappingModeSection(
                transformMappingMode,
                setTransformMappingMode,
                <>
                  <FileUploadField
                    label="Mapping File"
                    tooltip="Excel (.xlsx) mapping EMR fields to DHIS2 data elements."
                    value={transformForm.mapping_file}
                    onChange={(val) => setTransformForm({ ...transformForm, mapping_file: val })}
                    placeholder="Select or upload facility mapping file (.xlsx)"
                    accept=".xlsx,.xls,.csv"
                  />
                  <FileUploadField
                    label="Data Dictionary"
                    tooltip="Optional DHIS2 dictionary Excel (.xlsx) used to validate codes and option sets."
                    value={transformForm.dictionary_file}
                    onChange={(val) => setTransformForm({ ...transformForm, dictionary_file: val })}
                    placeholder="Leave empty to use packaged dictionary"
                    accept=".xlsx,.xls"
                  />
                  <FileUploadField
                    label="Value Mapping"
                    tooltip="Optional CSV translating EMR terms to DHIS2 codes."
                    value={transformForm.value_mapping_file}
                    onChange={(val) => setTransformForm({ ...transformForm, value_mapping_file: val })}
                    placeholder="Leave empty to use active value mappings"
                    accept=".csv"
                  />
                </>
              )}
            </FormSection>

            <div className="flex items-center justify-center gap-3 pt-3 border-t border-slate-100 dark:border-slate-800">
              <Button
                variant="primary"
                icon={<Shuffle className="w-4 h-4 mr-1.5" />}
                loading={isStreaming}
                disabled={isViewer || !transformForm.input_csv}
                onClick={handleTransform}
              >
                Run Transformation Pipeline
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      {/* 3. Import */}
      {subTab === 'import' && (
        <Card>
          <CardHeader>
            <CardTitle>Part 3: Import Transformed Data into DHIS2 Tracker</CardTitle>
          </CardHeader>
          <CardContent className="space-y-5">
            <FormSection step="1" title="Destination & Transformed File">
              <div className="grid grid-cols-1 xl:grid-cols-3 gap-4 items-start">
                <div className="xl:col-span-2">
                  <Dhis2TargetSelector
                    target={importTarget}
                    setTarget={setImportTarget}
                    vaultConns={vaultConns}
                  />
                </div>
                <FileUploadField
                  label="Transformed Tracker File"
                  tooltip="Converted .dhis2.json or .csv file ready to import into DHIS2."
                  value={importForm.input_csv}
                  onChange={(val) => setImportForm({ ...importForm, input_csv: val })}
                  placeholder="/data/exports/dhis2_tracker_import.dhis2.json"
                  accept=".json,.csv"
                />
              </div>
            </FormSection>

            <FormSection step="2" title="Import Engine">
              <TrackerEngineOptionsPanel
                form={importForm}
                setForm={setImportForm}
                isOpen={showAdvancedOptions}
                onToggle={() => setShowAdvancedOptions((v) => !v)}
                idPrefix="bahmni-import"
              />
            </FormSection>

            <RunSummaryBar
              items={[
                {
                  label: 'Destination',
                  value: importTarget === 'offline' ? 'Offline DHIS2' : importTarget === 'online' ? 'Online DHIS2' : 'Select destination',
                  tone: importTarget ? 'accent' : 'warning',
                },
                { label: 'Engine', value: `${importForm.use_tracker_api ? 'Tracker 2.41' : 'Legacy'} · Batch ${importForm.batch_size} · ${importForm.atomic_mode}` },
              ]}
            />

            <div className="flex items-center justify-center gap-3 pt-3 border-t border-slate-100 dark:border-slate-800">
              <Button
                variant="secondary"
                icon={<FileCheck className="w-4 h-4 mr-1.5" />}
                loading={isStreaming}
                disabled={isViewer || !importForm.input_csv || !importTarget}
                onClick={() => handleImportSubmit(true)}
              >
                Validate (Dry-Run)
              </Button>
              <Button
                variant="primary"
                icon={<Upload className="w-4 h-4 mr-1.5" />}
                loading={isStreaming}
                disabled={isViewer || !importForm.input_csv || !importTarget}
                onClick={() => handleImportSubmit(false)}
              >
                Import to DHIS2
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      {/* 4. Full Sync */}
      {subTab === 'sync' && (
        <Card>
          <CardHeader>
            <CardTitle>Part 4: Full End-to-End Synchronization</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <FormSection step="1" title="Source & Destination">
              <Dhis2TargetSelector
                target={syncTarget}
                setTarget={setSyncTarget}
                vaultConns={vaultConns}
              />

              <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-start">
                <SearchableFacilitySelect
                  label="Target Facility"
                  tooltip="Choose the facility to synchronize from Bahmni into DHIS2 Tracker."
                  value={syncForm.facility_name}
                  facilities={facilities}
                  onSelect={(fac) => {
                    const keepNid = canUseNeonatalNidTarget({
                      facilities,
                      facilityCode: fac.code || '',
                      facilityName: fac.name,
                      visitTypeName: syncForm.visit_type_name,
                      visitTypeNames: syncForm.visit_type_names,
                    });
                    setSyncForm({
                      ...syncForm,
                      facility_name: fac.name,
                      facility_code: fac.code || '',
                      neonatal_target: keepNid ? syncForm.neonatal_target : 'ncf',
                    });
                  }}
                />
                <div className="space-y-1.5">
                  <div className="flex justify-between items-center gap-2 min-h-[20px]">
                    <FieldLabel
                      htmlFor="bahmni-sync-visit-type-select"
                      label="Visit Type"
                      tooltip="Select one or more Bahmni visit types. Patients appearing in multiple selected visit types are merged into one record with all forms combined."
                    />
                    <button
                      type="button"
                      onClick={() =>
                        handleLoadVisitTypes(
                          'bahmni',
                          showCredsOverride
                            ? {
                                url: exportForm.emr_base_url,
                                username: exportForm.emr_username,
                                password: exportForm.emr_password,
                              }
                            : null
                        )
                      }
                      disabled={loadingVisitTypes}
                      className="text-[11px] font-bold text-teal-600 dark:text-teal-400 hover:underline flex items-center gap-1 shrink-0 cursor-pointer"
                    >
                      <RefreshCw className={`w-3 h-3 ${loadingVisitTypes ? 'animate-spin' : ''}`} />
                      Reload from EMR
                    </button>
                  </div>
                  <MultiVisitTypeSelect
                    id="bahmni-sync-visit-type-select"
                    ariaLabel="Visit Type"
                    value={syncForm.visit_type_names}
                    onChange={(nextList) => {
                      const nextLabel = nextList.join(', ');
                      const keepNid = canUseNeonatalNidTarget({
                        facilities,
                        facilityCode: syncForm.facility_code,
                        facilityName: syncForm.facility_name,
                        visitTypeName: nextLabel,
                        visitTypeNames: nextList,
                      });
                      setSyncForm({
                        ...syncForm,
                        visit_type_names: nextList,
                        visit_type_name: nextLabel,
                        neonatal_target: keepNid ? syncForm.neonatal_target : 'ncf',
                      });
                    }}
                    options={visitTypes.map((vt) => ({ value: vt.name, label: vt.name }))}
                  />
                </div>
              </div>

              <NeonatalTargetSelector
                value={syncForm.neonatal_target}
                onChange={(val) => setSyncForm({ ...syncForm, neonatal_target: val })}
                facilities={facilities}
                facilityCode={syncForm.facility_code}
                facilityName={syncForm.facility_name}
                visitTypeName={syncForm.visit_type_name}
                visitTypeNames={syncForm.visit_type_names}
                namePrefix="bahmni_sync"
              />
            </FormSection>

            <FormSection
              step="2"
              title="Date Range & Mapping"
              action={
                <>
                  <span className="text-slate-400 text-[11px]">Presets:</span>
                  {[
                    { key: 'all', label: 'All Time' },
                    { key: 'last30', label: 'Last 30 Days' },
                    { key: 'month', label: 'This Month' },
                    { key: 'year', label: 'This Year' },
                  ].map((p) => (
                    <button
                      key={p.key}
                      type="button"
                      onClick={() => applyDatePreset(p.key, 'sync')}
                      className="px-2 py-0.5 rounded text-[11px] font-medium bg-white dark:bg-slate-800 hover:bg-slate-200 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300 border border-slate-200/80 dark:border-slate-700 transition-colors cursor-pointer"
                    >
                      {p.label}
                    </button>
                  ))}
                </>
              }
            >
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-start">
                <DateInput
                  label="Start Date"
                  value={syncForm.start_date}
                  onChange={(e) => setSyncForm({ ...syncForm, start_date: e.target.value })}
                />
                <DateInput
                  label="End Date"
                  value={syncForm.end_date}
                  onChange={(e) => setSyncForm({ ...syncForm, end_date: e.target.value })}
                />
              </div>
              {syncDateInvalid && (
                <Alert variant="danger" description="End date must be the same as or later than the start date." />
              )}

              {renderMappingModeSection(
                syncMappingMode,
                setSyncMappingMode,
                <>
                  <FileUploadField
                    label="Mapping File"
                    tooltip="Optional Excel (.xlsx) mapping file (leave blank to use default system mapping)."
                    value={syncForm.mapping_path}
                    onChange={(val) => setSyncForm({ ...syncForm, mapping_path: val })}
                    placeholder="Leave empty to use default packaged mapping"
                    accept=".xlsx,.xls,.csv"
                  />
                  <FileUploadField
                    label="Data Dictionary"
                    tooltip="Optional DHIS2 dictionary (.xlsx) override."
                    value={syncForm.dict_path}
                    onChange={(val) => setSyncForm({ ...syncForm, dict_path: val })}
                    placeholder="Leave empty to use standard packaged dictionary"
                    accept=".xlsx,.xls"
                  />
                  <FileUploadField
                    label="Value Mapping"
                    tooltip="Optional CSV translating EMR terms to DHIS2 option codes."
                    value={syncForm.value_mapping_path}
                    onChange={(val) => setSyncForm({ ...syncForm, value_mapping_path: val })}
                    placeholder="Leave empty to use active value mappings"
                    accept=".csv"
                  />
                </>
              )}
            </FormSection>

            <FormSection step="3" title="Sync Options & Engine">
              <div className="grid grid-cols-1 md:grid-cols-3 gap-3 items-stretch">
                <OptionCard
                  id="bahmni-sync-incremental"
                  title="Incremental Delta Sync"
                  tooltip="Sync only records created or updated since the last facility watermark, speeding up repeat runs."
                  checked={Boolean(syncForm.incremental)}
                  onChange={(e) => setSyncForm({ ...syncForm, incremental: e.target.checked })}
                />
                <OptionCard
                  id="bahmni-sync-emit-fhir"
                  title="Emit FHIR R4 Bundle"
                  tooltip="Generate a validated HL7 FHIR R4 transaction bundle (Patient, Encounter, Observation, Condition, MedicationRequest & Provenance) alongside DHIS2 sync."
                  badge="Recommended"
                  checked={Boolean(syncForm.emit_fhir_bundle)}
                  onChange={(e) =>
                    setSyncForm({
                      ...syncForm,
                      emit_fhir_bundle: e.target.checked,
                      push_fhir_shr: e.target.checked ? syncForm.push_fhir_shr : false,
                    })
                  }
                />
                <OptionCard
                  id="bahmni-sync-push-shr"
                  title="Push to External FHIR SHR"
                  tooltip="Auto-enables FHIR bundle export and forwards it to your External SHR server."
                  badge={shrConfigured ? 'SHR Ready' : 'Not Configured'}
                  badgeVariant={shrConfigured ? 'primary' : 'warning'}
                  checked={Boolean(syncForm.push_fhir_shr)}
                  onChange={(e) =>
                    setSyncForm({
                      ...syncForm,
                      push_fhir_shr: e.target.checked,
                      emit_fhir_bundle: e.target.checked ? true : syncForm.emit_fhir_bundle,
                    })
                  }
                  footer={
                    !shrConfigured ? (
                      <Link to="/settings" className="underline font-semibold text-teal-700 dark:text-teal-300">
                        Configure fhir_shr in Settings
                      </Link>
                    ) : null
                  }
                />
              </div>

              <TrackerEngineOptionsPanel
                form={syncForm}
                setForm={setSyncForm}
                isOpen={showAdvancedOptions}
                onToggle={() => setShowAdvancedOptions((v) => !v)}
                idPrefix="bahmni-sync"
              />
            </FormSection>

            <RunSummaryBar
              items={[
                {
                  label: 'Target',
                  value: syncTarget === 'offline' ? 'Offline DHIS2' : syncTarget === 'online' ? 'Online DHIS2' : 'Select destination',
                  tone: syncTarget ? 'accent' : 'warning',
                },
                { label: 'Facility', value: syncForm.facility_code || syncForm.facility_name },
                { label: 'Visit', value: syncForm.visit_type_name || 'Select visit type' },
                ...(canUseNeonatalNidTarget({
                  facilities,
                  facilityCode: syncForm.facility_code,
                  facilityName: syncForm.facility_name,
                  visitTypeName: syncForm.visit_type_name,
                  visitTypeNames: syncForm.visit_type_names,
                })
                  ? [{ label: 'Neonatal Target', value: syncForm.neonatal_target === 'nid' ? 'EMR -> NID (2-Stage)' : 'To NCF', tone: syncForm.neonatal_target === 'nid' ? 'accent' : 'default' }]
                  : []),
                { label: 'Window', value: syncForm.incremental ? 'Incremental Delta' : `${syncForm.start_date}..${syncForm.end_date}` },
                { label: 'Engine', value: `Batch ${syncForm.batch_size} · ${syncForm.atomic_mode}` },
              ]}
              warnings={[
                syncForm.push_fhir_shr && !shrConfigured
                  ? 'External SHR push enabled but fhir_shr is not configured in Settings (push will be skipped).'
                  : '',
              ]}
            />

            <div className="flex items-center justify-center gap-3 pt-3 border-t border-slate-100 dark:border-slate-800">
              <Button
                variant="secondary"
                icon={<FileCheck className="w-4 h-4 mr-1.5" />}
                loading={isStreaming}
                disabled={isViewer || syncVisitInvalid || !syncTarget || syncDateInvalid}
                onClick={() => handleSyncSubmit(true)}
              >
                Validate (Dry-Run)
              </Button>
              <Button
                variant="primary"
                icon={<RotateCw className="w-4 h-4 mr-1.5" />}
                loading={isStreaming}
                disabled={isViewer || syncVisitInvalid || !syncTarget || syncDateInvalid}
                onClick={() => handleSyncSubmit(false)}
              >
                Start Full Bahmni Sync
              </Button>
            </div>
          </CardContent>
        </Card>
      )}
        </div>

        {/* Sticky Live Execution Panel on Desktop XL */}
        {(activeJobId || liveLogs.length > 0) && (
          <div className="xl:col-span-5 xl:sticky xl:top-20 min-w-0">
            <JobPanel
              jobId={activeJobId}
              jobState={jobState}
              logs={liveLogs}
              isStreaming={isStreaming}
              onCancel={isViewer ? undefined : cancelActiveJob}
              onReset={resetJob}
              title="Interoperability Job Execution"
            />
          </div>
        )}
      </div>

      <ConfirmDialog
        open={showConfirm}
        targetSystem={confirmPayload?.payload?.target === 'offline' ? 'dhis2_offline' : 'dhis2_online'}
        title="Confirm Live Execution"
        message={confirmPayload?.message || 'Are you sure you want to proceed?'}
        confirmText="Confirm & Run"
        onConfirm={() => {
          setShowConfirm(false);
          if (confirmPayload) {
            executeApiJob(confirmPayload.endpoint, confirmPayload.payload);
          }
        }}
        onCancel={() => setShowConfirm(false)}
      />
    </div>
  );
};

export default BahmniPage;
