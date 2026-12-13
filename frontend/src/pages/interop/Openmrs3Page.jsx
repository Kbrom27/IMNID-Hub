import React, { useState, useEffect } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  Download,
  Shuffle,
  Upload,
  RefreshCw,
  RotateCw,
  Info,
  FileCheck,
  CheckCircle2,
  AlertCircle,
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
} from '../../ui';
import { useAuth } from '../../context/AuthContext';
import { useToast } from '../../ui/ToastProvider';
import { useInteropJob } from './useInteropJob';
import { useVisitTypes } from './useVisitTypes';
import DirectoryPicker from './DirectoryPicker';
import FileUploadField from './FileUploadField';
import Dhis2TargetSelector from './Dhis2TargetSelector';
import NeonatalTargetSelector, { canUseNeonatalNidTarget } from './NeonatalTargetSelector';
import TrackerEngineOptionsPanel from './TrackerEngineOptionsPanel';
import SearchableFacilitySelect from './SearchableFacilitySelect';

const SUB_TABS = [
  { id: 'export', label: '1. Export EMR Data', icon: Download },
  { id: 'transform', label: '2. Transform to DHIS2', icon: Shuffle },
  { id: 'import', label: '3. Import to DHIS2', icon: Upload },
  { id: 'sync', label: '4. Full Sync Pipeline', icon: RotateCw },
];

/**
 * OpenMRS 3.x (O3) Interoperability Page
 * Standard 4-step workflow (Export, Transform, Import, Sync) with vault credentials and direct file upload capability.
 */
const Openmrs3Page = () => {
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
      'interop_o3',
      'interop_o3_export',
      'interop_o3_transform',
      'interop_o3_import',
      'interop_o3_scheduled',
    ],
  });

  const { visitTypes, loadingVisitTypes, visitTypeMsg, handleLoadVisitTypes } = useVisitTypes('o3');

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
    filename: 'openmrs3_export',
    extraction_mode: 'auto',
    output_format: 'both',
  });

  const [transformForm, setTransformForm] = useState({
    input_csv: '/data/exports/openmrs3_export.fhir.json',
    output_dir: '/data/exports',
    filename: 'dhis2_tracker_import',
    output_format: 'both',
  });

  const [importForm, setImportForm] = useState({
    input_csv: '/data/exports/dhis2_tracker_import.dhis2.json',
    dry_run: false,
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
    extraction_mode: 'auto',
    use_tracker_api: true,
    batch_size: 50,
    atomic_mode: 'OBJECT',
    incremental: false,
    emit_fhir_bundle: true,
    push_fhir_shr: false,
    neonatal_target: 'ncf',
  });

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

  const [verifyingMappings, setVerifyingMappings] = useState(false);
  const [mappingStats, setMappingStats] = useState(null);
  const [mappingError, setMappingError] = useState(null);

  const handleVerifyMappings = async () => {
    setVerifyingMappings(true);
    setMappingError(null);
    try {
      const res = await fetch('/api/v1/interop/o3/verify-mappings', { headers: authHeader() });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || 'Failed to verify mapping files');
      }
      setMappingStats(data);
    } catch (err) {
      setMappingError(err.message);
    } finally {
      setVerifyingMappings(false);
    }
  };

  const handleExport = () => {
    if (exportDateInvalid) {
      showToast('End date must be the same as or later than the start date.', 'error');
      return;
    }
    executeApiJob('/api/v1/interop/o3/export', exportForm);
  };

  const handleTransform = () => {
    executeApiJob('/api/v1/interop/o3/transform', transformForm);
  };

  const handleImportSubmit = (dryRun = false) => {
    if (!importTarget) {
      showToast('Please select a DHIS2 destination instance (Online or Offline)', 'error');
      return;
    }
    if (dryRun) {
      executeApiJob('/api/v1/interop/o3/import', { ...importForm, dry_run: true, target: importTarget });
    } else {
      setConfirmPayload({
        endpoint: '/api/v1/interop/o3/import',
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
    const syncPayload = { ...syncForm, neonatal_target: effectiveNeonatalTarget };
    if (dryRun) {
      executeApiJob('/api/v1/interop/o3/sync', { ...syncPayload, dry_run: true, target: syncTarget });
    } else {
      const targetLabel = syncTarget === 'online' ? 'Online DHIS2 (Central)' : 'Offline DHIS2 (Local)';
      setConfirmPayload({
        endpoint: '/api/v1/interop/o3/sync',
        payload: { ...syncPayload, dry_run: false, target: syncTarget },
        message:
          effectiveNeonatalTarget === 'nid'
            ? `This will execute the merged EMR to NID pipeline (OpenMRS 3 -> NCF, then NCF -> NID) directly into ${targetLabel}. Are you sure?`
            : `This will execute the full end-to-end sync pipeline from OpenMRS 3 directly into ${targetLabel}. Are you sure?`,
      });
      setShowConfirm(true);
    }
  };

  return (
    <div className="space-y-6 w-full">
      <PageHeader
        title="OpenMRS 3.x (O3) ⟷ DHIS2 Tracker"
        subtitle="Extract FHIR & REST patient encounters, transform to Tracker payloads, validate, or run full end-to-end sync."
        breadcrumbs={[
          { label: 'Interoperability', href: '/interop' },
          { label: 'OpenMRS 3.x Pipeline' },
        ]}
        actions={
          <Link
            to="/interop/scheduler?system=o3"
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
            <CardTitle>Part 1: Export EMR Data (OpenMRS 3.x)</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="p-3 bg-slate-50 dark:bg-slate-855 border border-slate-200 dark:border-slate-800 rounded-xl flex items-center justify-between text-xs">
              <div className="flex items-center gap-2.5">
                <div className="w-2.5 h-2.5 rounded-full bg-emerald-500 animate-pulse"></div>
                <div>
                  <span className="font-semibold text-slate-800 dark:text-slate-200">Saved OpenMRS 3 Connection:</span>
                  <span className="text-slate-600 dark:text-slate-400 font-mono ml-1.5">
                    {vaultConns.o3?.base_url || 'http://localhost/openmrs'} ({vaultConns.o3?.username || 'admin'})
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
                  placeholder={vaultConns.o3?.base_url || 'http://localhost/openmrs'}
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
                id="o3-export-facility"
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
                  <label htmlFor="o3-visit-type-select" className="text-xs font-semibold text-slate-700 dark:text-slate-300">Visit Type</label>
                  <button
                    type="button"
                    onClick={() =>
                      handleLoadVisitTypes(
                        'o3',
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
                  id="o3-visit-type-select"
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
              <Select
                label="Extraction Protocol"
                value={exportForm.extraction_mode}
                onChange={(e) => setExportForm({ ...exportForm, extraction_mode: e.target.value })}
                options={[
                  { value: 'auto', label: 'Auto (FHIR R4 + OpenMRS REST v1)' },
                  { value: 'fhir', label: 'FHIR R4 Only (/ws/fhir2/R4)' },
                  { value: 'rest', label: 'OpenMRS REST v1 Only' },
                ]}
              />
              <Select
                label="Output Format"
                tooltip="Choose FHIR R4 JSON, CSV, or both (recommended for offline LAN sharing)."
                value={exportForm.output_format}
                onChange={(e) => setExportForm({ ...exportForm, output_format: e.target.value })}
                options={[
                  { value: 'both', label: 'HL7 FHIR R4 Bundle (.fhir.json) + CSV (Recommended)' },
                  { value: 'fhir_json', label: 'HL7 FHIR R4 Transaction Bundle (.fhir.json) Only' },
                  { value: 'fhir_ndjson', label: 'HL7 FHIR R4 Bulk NDJSON (.fhir.ndjson.zip)' },
                  { value: 'csv', label: 'CSV Only (Legacy)' },
                ]}
              />
            </div>

            <div className="flex items-center justify-center gap-3 pt-3 border-t border-slate-100 dark:border-slate-800">
              <Button
                variant="primary"
                icon={<Download className="w-4 h-4 mr-1.5" />}
                loading={isStreaming}
                disabled={isViewer || exportDateInvalid}
                onClick={handleExport}
              >
                Export O3 Patients
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      {/* 2. Transform */}
      {subTab === 'transform' && (
        <Card>
          <CardHeader>
            <CardTitle>Part 2: Transform O3 Data to DHIS2 Tracker Format</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <FileUploadField
              label="Exported O3 File"
              tooltip="Exported FHIR R4 (.json) or CSV data produced in Part 1."
              value={transformForm.input_csv}
              onChange={(val) => setTransformForm({ ...transformForm, input_csv: val })}
              placeholder="/data/exports/openmrs3_export.fhir.json"
              accept=".json,.csv"
            />

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-2">
              <DirectoryPicker
                label="Output Directory"
                value={transformForm.output_dir}
                onChange={(dir) => setTransformForm({ ...transformForm, output_dir: dir })}
              />
              <TextInput
                label="Output Filename"
                tooltip="Base filename used for generated transformed files (without file extension)."
                value={transformForm.filename}
                onChange={(e) => setTransformForm({ ...transformForm, filename: e.target.value })}
              />
              <div className="col-span-1 md:col-span-2">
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
            </div>

            {/* Packaged Mapping Files Verification */}
            <div className="p-3.5 bg-slate-50 dark:bg-slate-850/60 border border-slate-200 dark:border-slate-800 rounded-xl space-y-2.5">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-800 dark:text-slate-200">
                  <Info className="w-4 h-4 text-teal-600 dark:text-teal-400 shrink-0" />
                  <span>Packaged Mapping Files (Resources/O3)</span>
                </div>
                <Button
                  variant="outline"
                  size="sm"
                  icon={<FileCheck className="w-3.5 h-3.5 text-teal-600 dark:text-teal-400" />}
                  loading={verifyingMappings}
                  onClick={handleVerifyMappings}
                >
                  Verify Mapping Files
                </Button>
              </div>

              {mappingError && (
                <div className="flex items-center gap-2 p-2.5 bg-rose-50/80 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-900/70 border-l-[3px] border-l-rose-500 rounded-lg text-xs text-rose-800 dark:text-rose-200">
                  <AlertCircle className="w-4 h-4 shrink-0 text-rose-600 dark:text-rose-400" />
                  <span>{mappingError}</span>
                </div>
              )}

              {mappingStats && (
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 pt-1 text-xs">
                  <div className="p-2 bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-lg">
                    <span className="text-[10px] text-slate-500 block uppercase font-bold tracking-wider">Maternal</span>
                    <span className="text-emerald-600 dark:text-emerald-400 font-semibold">{mappingStats.maternal_mapping?.rows} rows</span>
                  </div>
                  <div className="p-2 bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-lg">
                    <span className="text-[10px] text-slate-500 block uppercase font-bold tracking-wider">Neonatal</span>
                    <span className="text-emerald-600 dark:text-emerald-400 font-semibold">{mappingStats.neonatal_mapping?.rows} rows</span>
                  </div>
                  <div className="p-2 bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-lg">
                    <span className="text-[10px] text-slate-500 block uppercase font-bold tracking-wider">Value Mappings</span>
                    <span className="text-emerald-600 dark:text-emerald-400 font-semibold">{mappingStats.value_mapping?.rows} rows</span>
                  </div>
                  <div className="p-2 bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-lg">
                    <span className="text-[10px] text-slate-500 block uppercase font-bold tracking-wider">Metadata JSON</span>
                    {mappingStats.metadata_json?.exists ? (
                      <span className="text-emerald-600 dark:text-emerald-400 font-semibold flex items-center gap-1">
                        <CheckCircle2 className="w-3.5 h-3.5" /> Verified
                      </span>
                    ) : (
                      <span className="text-rose-600 dark:text-rose-400 font-semibold flex items-center gap-1">
                        <AlertCircle className="w-3.5 h-3.5" /> Missing
                      </span>
                    )}
                  </div>
                </div>
              )}
            </div>

            <div className="flex items-center justify-center gap-3 pt-3 border-t border-slate-100 dark:border-slate-800">
              <Button
                variant="primary"
                icon={<Shuffle className="w-4 h-4 mr-1.5" />}
                loading={isStreaming}
                disabled={isViewer || !transformForm.input_csv}
                onClick={handleTransform}
              >
                Transform O3 Export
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
              label="Transformed Tracker File"
              tooltip="Converted .dhis2.json or .csv file from Part 2 ready to import into DHIS2."
              value={importForm.input_csv}
              onChange={(val) => setImportForm({ ...importForm, input_csv: val })}
              placeholder="/data/exports/dhis2_tracker_import.dhis2.json"
              accept=".json,.csv"
            />

            <TrackerEngineOptionsPanel
              form={importForm}
              setForm={setImportForm}
              isOpen={showAdvancedOptions}
              onToggle={() => setShowAdvancedOptions((v) => !v)}
              idPrefix="o3-import"
            />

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
            {/* OpenMRS 3 Connection */}
            <div className="p-3 bg-slate-50 dark:bg-slate-855 border border-slate-200 dark:border-slate-800 rounded-xl flex items-center justify-between text-xs">
              <div className="flex items-center gap-2.5">
                <div className="w-2.5 h-2.5 rounded-full bg-emerald-500 animate-pulse"></div>
                <div>
                  <span className="font-semibold text-slate-800 dark:text-slate-200">OpenMRS 3 Source:</span>
                  <span className="text-slate-600 dark:text-slate-400 font-mono ml-1.5">
                    {vaultConns.o3?.base_url || 'http://localhost/openmrs'} ({vaultConns.o3?.username || 'admin'})
                  </span>
                </div>
              </div>
              <button
                type="button"
                onClick={() => {
                  if (showCredsOverride) {
                    setSyncForm((prev) => ({ ...prev, emr_base_url: '', emr_username: '', emr_password: '' }));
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
                  value={syncForm.emr_base_url || ''}
                  onChange={(e) => setSyncForm({ ...syncForm, emr_base_url: e.target.value })}
                  placeholder={vaultConns.o3?.base_url || 'http://localhost/openmrs'}
                />
                <TextInput
                  label="Username"
                  value={syncForm.emr_username || ''}
                  onChange={(e) => setSyncForm({ ...syncForm, emr_username: e.target.value })}
                  placeholder="admin"
                />
                <TextInput
                  label="Password"
                  type="password"
                  value={syncForm.emr_password || ''}
                  onChange={(e) => setSyncForm({ ...syncForm, emr_password: e.target.value })}
                  placeholder="••••••••"
                />
              </div>
            )}

            <Dhis2TargetSelector
              target={syncTarget}
              setTarget={setSyncTarget}
              vaultConns={vaultConns}
            />

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <SearchableFacilitySelect
                id="o3-sync-facility"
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
                  <label htmlFor="o3-sync-visit-type-select" className="text-xs font-semibold text-slate-700 dark:text-slate-300">Visit Type</label>
                  <button
                    type="button"
                    onClick={() =>
                      handleLoadVisitTypes(
                        'o3',
                        showCredsOverride
                          ? {
                              url: syncForm.emr_base_url,
                              username: syncForm.emr_username,
                              password: syncForm.emr_password,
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
                  id="o3-sync-visit-type-select"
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
              {/* Date Presets Row */}
              <div className="col-span-1 md:col-span-2 flex items-center justify-between border-t border-slate-100 dark:border-slate-800 pt-3">
                <span className="text-xs font-semibold text-slate-700 dark:text-slate-300">
                  Visit Date Range Filter
                </span>
                <div className="flex items-center gap-1.5 text-xs">
                  <span className="text-slate-400 mr-0.5 text-[11px]">Presets:</span>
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
                <div className="col-span-1 md:col-span-2">
                  <Alert variant="danger" description="End date must be the same as or later than the start date." />
                </div>
              )}
              <Select
                label="Extraction Protocol"
                value={syncForm.extraction_mode}
                onChange={(e) => setSyncForm({ ...syncForm, extraction_mode: e.target.value })}
                options={[
                  { value: 'auto', label: 'Auto (FHIR R4 + OpenMRS REST v1)' },
                  { value: 'fhir', label: 'FHIR R4 Only (/ws/fhir2/R4)' },
                  { value: 'rest', label: 'OpenMRS REST v1 Only' },
                ]}
              />
              <div className="col-span-1 md:col-span-2 space-y-2.5 pt-1">
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  <OptionCard
                    id="o3-sync-incremental"
                    title="Incremental Delta Sync"
                    description="Sync only records created or updated since the last facility watermark"
                    tooltip="Speeds up repeat runs by resuming from the last clean facility checkpoint."
                    checked={Boolean(syncForm.incremental)}
                    onChange={(e) => setSyncForm({ ...syncForm, incremental: e.target.checked })}
                  />
                  <OptionCard
                    id="o3-sync-emit-fhir"
                    title="Emit FHIR R4 Bundle"
                    description="Generate a validated HL7 FHIR R4 transaction bundle alongside DHIS2 sync"
                    tooltip="Includes Patient, Encounter, Observation, Condition, MedicationRequest & Provenance."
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
                </div>
                <OptionCard
                  id="o3-sync-push-shr"
                  indented={true}
                  title="Push to External FHIR SHR"
                  description="Auto-enables FHIR bundle export and forwards it to your External SHR server"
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
                      <span>
                        Configure <Link to="/settings" className="underline font-semibold text-teal-700 dark:text-teal-300">External FHIR R4 Server (fhir_shr) in Settings</Link> to push externally (currently skipped if unchecked).
                      </span>
                    ) : null
                  }
                />
              </div>
              <div className="col-span-1 md:col-span-2">
                <NeonatalTargetSelector
                  value={syncForm.neonatal_target}
                  onChange={(val) => setSyncForm({ ...syncForm, neonatal_target: val })}
                  facilities={facilities}
                  facilityCode={syncForm.facility_code}
                  facilityName={syncForm.facility_name}
                  visitTypeName={syncForm.visit_type_name}
                  namePrefix="o3_sync"
                />
              </div>
              <div className="col-span-1 md:col-span-2">
                <TrackerEngineOptionsPanel
                  form={syncForm}
                  setForm={setSyncForm}
                  isOpen={showAdvancedOptions}
                  onToggle={() => setShowAdvancedOptions((v) => !v)}
                  idPrefix="o3-sync"
                />
              </div>
              <div className="col-span-1 md:col-span-2">
                <RunSummaryBar
                  items={[
                    {
                      label: 'Target',
                      value: syncTarget === 'offline' ? 'Offline DHIS2' : syncTarget === 'online' ? 'Online DHIS2' : 'Select destination',
                      tone: syncTarget ? 'accent' : 'warning',
                    },
                    { label: 'Facility', value: syncForm.facility_code || syncForm.facility_name },
                    { label: 'Visit', value: syncForm.visit_type_name },
                    ...(canUseNeonatalNidTarget({
                      facilities,
                      facilityCode: syncForm.facility_code,
                      facilityName: syncForm.facility_name,
                      visitTypeName: syncForm.visit_type_name,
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
              </div>
            </div>

            <div className="flex items-center justify-center gap-3 pt-3 border-t border-slate-100 dark:border-slate-800">
              <Button
                variant="secondary"
                icon={<FileCheck className="w-4 h-4 mr-1.5" />}
                loading={isStreaming}
                disabled={isViewer || !syncTarget || syncDateInvalid}
                onClick={() => handleSyncSubmit(true)}
              >
                Validate (Dry-Run)
              </Button>
              <Button
                variant="primary"
                icon={<RotateCw className="w-4 h-4 mr-1.5" />}
                loading={isStreaming}
                disabled={isViewer || !syncTarget || syncDateInvalid}
                onClick={() => handleSyncSubmit(false)}
              >
                Run Full O3 Sync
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

export default Openmrs3Page;
