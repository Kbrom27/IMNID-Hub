import React, { useState, useEffect } from 'react';
import { Link } from 'react-router-dom';
import {
  Download,
  Shuffle,
  Upload,
  RefreshCw,
  RotateCw,
  CheckCircle2,
  Info,
  FileCheck,
  SlidersHorizontal,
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
  Checkbox,
  JobPanel,
  ConfirmDialog,
  Alert,
} from '../../ui';
import { useAuth } from '../../context/AuthContext';
import { useToast } from '../../ui/ToastProvider';
import { useInteropJob } from './useInteropJob';
import { useVisitTypes } from './useVisitTypes';
import DirectoryPicker from './DirectoryPicker';
import FileUploadField from './FileUploadField';
import Dhis2TargetSelector from './Dhis2TargetSelector';
import NeonatalTargetSelector, { canUseNeonatalNidTarget } from './NeonatalTargetSelector';
import SearchableFacilitySelect from './SearchableFacilitySelect';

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

  const [subTab, setSubTab] = useState('export');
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
    executeApiJob('/api/v1/interop/bahmni/export', exportForm);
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
    const eligibleNid = canUseNeonatalNidTarget({
      facilities,
      facilityCode: syncForm.facility_code,
      facilityName: syncForm.facility_name,
      visitTypeName: syncForm.visit_type_name,
    });
    const effectiveNeonatalTarget = eligibleNid && syncForm.neonatal_target === 'nid' ? 'nid' : 'ncf';
    const baseSyncPayload =
      syncMappingMode === 'system'
        ? {
            ...syncForm,
            neonatal_target: effectiveNeonatalTarget,
            mapping_path: undefined,
            dict_path: undefined,
            value_mapping_path: undefined,
            mapping_mode: 'system',
          }
        : {
            ...syncForm,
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
        <div className="space-y-3 pt-1">{uploadFields}</div>
      )}
    </div>
  );

  return (
    <div className="space-y-6 w-full">
      <PageHeader
        title="Bahmni EMR ⟷ DHIS2 Tracker"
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

      {/* Sub-tab navigation */}
      <div className="flex flex-wrap gap-2 p-1.5 bg-slate-100 dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700">
        {SUB_TABS.map((sub) => {
          const Icon = sub.icon;
          const isSelected = subTab === sub.id;
          return (
            <button
              key={sub.id}
              onClick={() => setSubTab(sub.id)}
              className={`flex-1 min-w-[140px] flex items-center justify-center gap-2.5 py-2.5 px-4 rounded-lg text-sm font-bold transition-all ${
                isSelected
                  ? 'bg-white dark:bg-slate-900 text-teal-800 dark:text-teal-300 shadow-xs border border-slate-200 dark:border-slate-700 ring-1 ring-teal-500/20'
                  : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 hover:bg-slate-200/60 dark:hover:bg-slate-700'
              }`}
            >
              <Icon className={`w-4 h-4 ${isSelected ? 'text-teal-600 dark:text-teal-400' : 'text-slate-400'}`} />
              <span>{sub.label}</span>
            </button>
          );
        })}
      </div>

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

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <SearchableFacilitySelect
                label="Target Facility"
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

              <div>
                <div className="flex justify-between items-center mb-1">
                  <label htmlFor="bahmni-visit-type-select" className="text-xs font-semibold text-slate-700 dark:text-slate-300">Visit Type</label>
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
                    className="text-[11px] font-bold text-teal-600 dark:text-teal-400 hover:underline flex items-center gap-1"
                  >
                    <RefreshCw className={`w-3 h-3 ${loadingVisitTypes ? 'animate-spin' : ''}`} />
                    Reload from EMR
                  </button>
                </div>
                <Select
                  id="bahmni-visit-type-select"
                  aria-label="Visit Type"
                  value={exportForm.visit_type_name}
                  onChange={(e) => setExportForm({ ...exportForm, visit_type_name: e.target.value })}
                  options={visitTypes.map((vt) => ({ value: vt.name, label: vt.name }))}
                />
              </div>

              {/* Date Presets Row */}
              <div className="col-span-1 md:col-span-2 flex items-center justify-between border-t border-slate-100 dark:border-slate-800 pt-3">
                <span className="text-xs font-semibold text-slate-700 dark:text-slate-300">
                  Visit Date Range Filter
                </span>
                <div className="flex items-center gap-1.5 text-xs">
                  <span className="text-slate-400 mr-0.5 text-[11px]">Presets:</span>
                  <button
                    type="button"
                    onClick={() => applyDatePreset('all', 'export')}
                    className="px-2 py-0.5 rounded text-[11px] font-medium bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300 transition-colors"
                  >
                    All Time
                  </button>
                  <button
                    type="button"
                    onClick={() => applyDatePreset('last30', 'export')}
                    className="px-2 py-0.5 rounded text-[11px] font-medium bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300 transition-colors"
                  >
                    Last 30 Days
                  </button>
                  <button
                    type="button"
                    onClick={() => applyDatePreset('month', 'export')}
                    className="px-2 py-0.5 rounded text-[11px] font-medium bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300 transition-colors"
                  >
                    This Month
                  </button>
                  <button
                    type="button"
                    onClick={() => applyDatePreset('year', 'export')}
                    className="px-2 py-0.5 rounded text-[11px] font-medium bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300 transition-colors"
                  >
                    This Year
                  </button>
                </div>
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
              {exportDateInvalid && (
                <div className="col-span-1 md:col-span-2">
                  <Alert variant="danger" description="End date must be the same as or later than the start date." />
                </div>
              )}

              <DirectoryPicker
                label="Output Directory"
                value={exportForm.output_dir}
                onChange={(dir) => setExportForm({ ...exportForm, output_dir: dir })}
              />
              <TextInput
                label="Output File Base Name"
                value={exportForm.filename}
                onChange={(e) => setExportForm({ ...exportForm, filename: e.target.value })}
              />
              <div className="col-span-1 md:col-span-2">
                <Select
                  label="Output Format (HL7 FHIR R4 Standard / Offline LAN)"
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
            </div>

            <div className="flex items-center justify-center gap-3 pt-3 border-t border-slate-100 dark:border-slate-800">
              <Button
                variant="primary"
                icon={<Download className="w-4 h-4 mr-1.5" />}
                loading={isStreaming}
                disabled={isViewer || exportDateInvalid}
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
          <CardContent className="space-y-4">
            <FileUploadField
              label="1. Exported EMR Data (HL7 FHIR R4 Bundle .json or .csv)"
              value={transformForm.input_csv}
              onChange={(val) => setTransformForm({ ...transformForm, input_csv: val })}
              placeholder="/data/exports/openmrs_export.fhir.json"
              accept=".json,.csv"
            />

            {renderMappingModeSection(
              transformMappingMode,
              setTransformMappingMode,
              <>
                <FileUploadField
                  label="2. Mapping Excel File (.xlsx)"
                  value={transformForm.mapping_file}
                  onChange={(val) => setTransformForm({ ...transformForm, mapping_file: val })}
                  placeholder="Select or upload facility mapping file (.xlsx)"
                  accept=".xlsx,.xls,.csv"
                />
                <FileUploadField
                  label="3. Dictionary Excel File (.xlsx, optional)"
                  value={transformForm.dictionary_file}
                  onChange={(val) => setTransformForm({ ...transformForm, dictionary_file: val })}
                  placeholder="Leave empty to use packaged dictionary"
                  accept=".xlsx,.xls"
                />
                <FileUploadField
                  label="4. Value Mapping File (.csv, optional)"
                  value={transformForm.value_mapping_file}
                  onChange={(val) => setTransformForm({ ...transformForm, value_mapping_file: val })}
                  placeholder="Leave empty to use active value mappings"
                  accept=".csv"
                />
              </>
            )}

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-2">
              <DirectoryPicker
                label="Output Directory"
                value={transformForm.output_dir}
                onChange={(dir) => setTransformForm({ ...transformForm, output_dir: dir })}
              />
              <TextInput
                label="Output File Base Name"
                value={transformForm.filename}
                onChange={(e) => setTransformForm({ ...transformForm, filename: e.target.value })}
              />
              <div className="col-span-1 md:col-span-2">
                <Select
                  label="Transformed Output Format"
                  value={transformForm.output_format}
                  onChange={(e) => setTransformForm({ ...transformForm, output_format: e.target.value })}
                  options={[
                    { value: 'both', label: 'DHIS2 Tracker JSON (.dhis2.json) + Companion CSV (Recommended)' },
                    { value: 'dhis2_json', label: 'DHIS2 Tracker JSON (.dhis2.json) Only' },
                    { value: 'csv', label: 'CSV Only (Legacy)' },
                  ]}
                />
              </div>
            </div>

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
          <CardContent className="space-y-4">
            <Dhis2TargetSelector
              target={importTarget}
              setTarget={setImportTarget}
              vaultConns={vaultConns}
            />

            <FileUploadField
              label="Transformed DHIS2 Tracker File (.dhis2.json or .csv)"
              value={importForm.input_csv}
              onChange={(val) => setImportForm({ ...importForm, input_csv: val })}
              placeholder="/data/exports/dhis2_tracker_import.dhis2.json"
              accept=".json,.csv"
            />

            <div className="border border-slate-200 dark:border-slate-800 rounded-xl overflow-hidden">
              <button
                type="button"
                onClick={() => setShowAdvancedOptions((v) => !v)}
                className="w-full px-3.5 py-2.5 bg-slate-50 dark:bg-slate-800/40 flex items-center justify-between text-xs font-semibold text-slate-700 dark:text-slate-300 cursor-pointer"
              >
                <span className="flex items-center gap-1.5">
                  <SlidersHorizontal className="w-3.5 h-3.5 text-teal-600" />
                  Advanced DHIS2 Tracker Engine Options (Batch Size: {importForm.batch_size}, Atomic: {importForm.atomic_mode})
                </span>
                <span className="text-[11px] text-teal-600 dark:text-teal-400">{showAdvancedOptions ? 'Hide' : 'Configure'}</span>
              </button>
              {showAdvancedOptions && (
                <div className="p-3.5 grid grid-cols-1 md:grid-cols-3 gap-3 border-t border-slate-200 dark:border-slate-800">
                  <div className="flex items-center">
                    <Checkbox
                      label="Use DHIS2 2.41 Batched Tracker API"
                      checked={Boolean(importForm.use_tracker_api)}
                      onChange={(e) => setImportForm({ ...importForm, use_tracker_api: e.target.checked })}
                    />
                  </div>
                  <TextInput
                    label="Batch Size (1–200)"
                    type="number"
                    min={1}
                    max={200}
                    value={String(importForm.batch_size)}
                    onChange={(e) => setImportForm({ ...importForm, batch_size: Math.min(200, Math.max(1, Number(e.target.value) || 50)) })}
                  />
                  <Select
                    label="Atomic Mode"
                    value={importForm.atomic_mode}
                    onChange={(e) => setImportForm({ ...importForm, atomic_mode: e.target.value })}
                    options={[
                      { value: 'OBJECT', label: 'OBJECT (Partial batch commit + self-heal)' },
                      { value: 'ALL', label: 'ALL (All-or-nothing batch)' },
                    ]}
                  />
                </div>
              )}
            </div>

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
            <Dhis2TargetSelector
              target={syncTarget}
              setTarget={setSyncTarget}
              vaultConns={vaultConns}
            />

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <SearchableFacilitySelect
                label="Target Facility"
                value={syncForm.facility_name}
                facilities={facilities}
                onSelect={(fac) => {
                  const keepNid = canUseNeonatalNidTarget({
                    facilities,
                    facilityCode: fac.code || '',
                    facilityName: fac.name,
                    visitTypeName: syncForm.visit_type_name,
                  });
                  setSyncForm({
                    ...syncForm,
                    facility_name: fac.name,
                    facility_code: fac.code || '',
                    neonatal_target: keepNid ? syncForm.neonatal_target : 'ncf',
                  });
                }}
              />
              <div>
                <div className="flex justify-between items-center mb-1">
                  <label htmlFor="bahmni-sync-visit-type-select" className="text-xs font-semibold text-slate-700 dark:text-slate-300">Visit Type</label>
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
                    className="text-[11px] font-bold text-teal-600 dark:text-teal-400 hover:underline flex items-center gap-1"
                  >
                    <RefreshCw className={`w-3 h-3 ${loadingVisitTypes ? 'animate-spin' : ''}`} />
                    Reload from EMR
                  </button>
                </div>
                <Select
                  id="bahmni-sync-visit-type-select"
                  aria-label="Visit Type"
                  value={syncForm.visit_type_name}
                  onChange={(e) => {
                    const nextVt = e.target.value;
                    const keepNid = canUseNeonatalNidTarget({
                      facilities,
                      facilityCode: syncForm.facility_code,
                      facilityName: syncForm.facility_name,
                      visitTypeName: nextVt,
                    });
                    setSyncForm({
                      ...syncForm,
                      visit_type_name: nextVt,
                      neonatal_target: keepNid ? syncForm.neonatal_target : 'ncf',
                    });
                  }}
                  options={visitTypes.map((vt) => ({ value: vt.name, label: vt.name }))}
                />
              </div>

              {/* Date Presets */}
              <div className="md:col-span-2 flex flex-col sm:flex-row sm:items-center justify-between gap-2 pt-1 pb-1">
                <span className="text-xs font-semibold text-slate-700 dark:text-slate-300">Quick Date Presets:</span>
                <div className="flex flex-wrap gap-1.5">
                  <button
                    type="button"
                    onClick={() => applyDatePreset('all', 'sync')}
                    className="px-2 py-0.5 rounded text-[11px] font-medium bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300 transition-colors"
                  >
                    All Time
                  </button>
                  <button
                    type="button"
                    onClick={() => applyDatePreset('last30', 'sync')}
                    className="px-2 py-0.5 rounded text-[11px] font-medium bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300 transition-colors"
                  >
                    Last 30 Days
                  </button>
                  <button
                    type="button"
                    onClick={() => applyDatePreset('month', 'sync')}
                    className="px-2 py-0.5 rounded text-[11px] font-medium bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300 transition-colors"
                  >
                    This Month
                  </button>
                  <button
                    type="button"
                    onClick={() => applyDatePreset('year', 'sync')}
                    className="px-2 py-0.5 rounded text-[11px] font-medium bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300 transition-colors"
                  >
                    This Year
                  </button>
                </div>
              </div>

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
              {syncDateInvalid && (
                <div className="md:col-span-2">
                  <Alert variant="danger" description="End date must be the same as or later than the start date." />
                </div>
              )}
            </div>

            {renderMappingModeSection(
              syncMappingMode,
              setSyncMappingMode,
              <>
                <FileUploadField
                  label="Mapping Excel File (.xlsx, optional)"
                  value={syncForm.mapping_path}
                  onChange={(val) => setSyncForm({ ...syncForm, mapping_path: val })}
                  placeholder="Leave empty to use default packaged mapping"
                  accept=".xlsx,.xls,.csv"
                />
                <FileUploadField
                  label="Dictionary Excel File (.xlsx, optional)"
                  value={syncForm.dict_path}
                  onChange={(val) => setSyncForm({ ...syncForm, dict_path: val })}
                  placeholder="Leave empty to use standard packaged dictionary"
                  accept=".xlsx,.xls"
                />
                <FileUploadField
                  label="Value Mapping File (.csv, optional)"
                  value={syncForm.value_mapping_path}
                  onChange={(val) => setSyncForm({ ...syncForm, value_mapping_path: val })}
                  placeholder="Leave empty to use active value mappings"
                  accept=".csv"
                />
              </>
            )}

            <NeonatalTargetSelector
              value={syncForm.neonatal_target}
              onChange={(val) => setSyncForm({ ...syncForm, neonatal_target: val })}
              facilities={facilities}
              facilityCode={syncForm.facility_code}
              facilityName={syncForm.facility_name}
              visitTypeName={syncForm.visit_type_name}
              namePrefix="bahmni_sync"
            />

            <div className="flex flex-wrap items-center gap-5 pt-2">
              <Checkbox
                label="Incremental Delta Sync (resume from facility watermark)"
                checked={Boolean(syncForm.incremental)}
                onChange={(e) => setSyncForm({ ...syncForm, incremental: e.target.checked })}
              />
              <Checkbox
                label="Emit Validated HL7 FHIR R4 Transaction Bundle (Patient + Encounter + Observation + Condition + MedicationRequest + Provenance)"
                checked={Boolean(syncForm.emit_fhir_bundle)}
                onChange={(e) =>
                  setSyncForm({
                    ...syncForm,
                    emit_fhir_bundle: e.target.checked,
                    push_fhir_shr: e.target.checked ? syncForm.push_fhir_shr : false,
                  })
                }
              />
              <Checkbox
                label="Push FHIR R4 Transaction Bundle to External FHIR SHR (configured in Settings)"
                checked={Boolean(syncForm.push_fhir_shr)}
                onChange={(e) =>
                  setSyncForm({
                    ...syncForm,
                    push_fhir_shr: e.target.checked,
                    emit_fhir_bundle: e.target.checked ? true : syncForm.emit_fhir_bundle,
                  })
                }
              />
            </div>

            {syncForm.push_fhir_shr && !shrConfigured && (
              <Alert
                variant="warning"
                description="External FHIR R4 Server (fhir_shr) is not configured in Settings yet — SHR push will be skipped until configured."
              />
            )}

            <div className="border border-slate-200 dark:border-slate-800 rounded-xl overflow-hidden">
              <button
                type="button"
                onClick={() => setShowAdvancedOptions((v) => !v)}
                className="w-full px-3.5 py-2.5 bg-slate-50 dark:bg-slate-800/40 flex items-center justify-between text-xs font-semibold text-slate-700 dark:text-slate-300 cursor-pointer"
              >
                <span className="flex items-center gap-1.5">
                  <SlidersHorizontal className="w-3.5 h-3.5 text-teal-600" />
                  Advanced DHIS2 Tracker Engine Options (Batch Size: {syncForm.batch_size}, Atomic: {syncForm.atomic_mode})
                </span>
                <span className="text-[11px] text-teal-600 dark:text-teal-400">{showAdvancedOptions ? 'Hide' : 'Configure'}</span>
              </button>
              {showAdvancedOptions && (
                <div className="p-3.5 grid grid-cols-1 md:grid-cols-3 gap-3 border-t border-slate-200 dark:border-slate-800">
                  <div className="flex items-center">
                    <Checkbox
                      label="Use DHIS2 2.41 Batched Tracker API"
                      checked={Boolean(syncForm.use_tracker_api)}
                      onChange={(e) => setSyncForm({ ...syncForm, use_tracker_api: e.target.checked })}
                    />
                  </div>
                  <TextInput
                    label="Batch Size (1–200)"
                    type="number"
                    min={1}
                    max={200}
                    value={String(syncForm.batch_size)}
                    onChange={(e) => setSyncForm({ ...syncForm, batch_size: Math.min(200, Math.max(1, Number(e.target.value) || 50)) })}
                  />
                  <Select
                    label="Atomic Mode"
                    value={syncForm.atomic_mode}
                    onChange={(e) => setSyncForm({ ...syncForm, atomic_mode: e.target.value })}
                    options={[
                      { value: 'OBJECT', label: 'OBJECT (Partial batch commit + self-heal)' },
                      { value: 'ALL', label: 'ALL (All-or-nothing batch)' },
                    ]}
                  />
                </div>
              )}
            </div>

            <div className="flex items-center justify-center gap-3 pt-3 border-t border-slate-100 dark:border-slate-800">
              <Button
                variant="secondary"
                icon={<FileCheck className="w-4 h-4 mr-1.5" />}
                loading={isStreaming}
                disabled={isViewer || !syncForm.visit_type_name || !syncTarget || syncDateInvalid}
                onClick={() => handleSyncSubmit(true)}
              >
                Validate (Dry-Run)
              </Button>
              <Button
                variant="primary"
                icon={<RotateCw className="w-4 h-4 mr-1.5" />}
                loading={isStreaming}
                disabled={isViewer || !syncForm.visit_type_name || !syncTarget || syncDateInvalid}
                onClick={() => handleSyncSubmit(false)}
              >
                Start Full Bahmni Sync
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      {/* Progress & Live Logs */}
      <JobPanel
        jobId={activeJobId}
        jobState={jobState}
        logs={liveLogs}
        isStreaming={isStreaming}
        onCancel={isViewer ? undefined : cancelActiveJob}
        onReset={resetJob}
        title="Interoperability Job Execution"
      />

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
