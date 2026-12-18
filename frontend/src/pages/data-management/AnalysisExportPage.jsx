import React, { useState, useEffect, useCallback, useMemo } from 'react';
import { Download, Globe, Laptop, Search, X } from 'lucide-react';
import {
  PageHeader,
  Card,
  CardContent,
  Button,
  Select,
  TextInput,
  DateInput,
  JobPanel,
  DirectoryPicker,
  FormSection,
} from '../../ui';
import { useToast } from '../../ui/ToastProvider';
import { useAuth } from '../../context/AuthContext';
import { useDataManagementJob } from './useDataManagementJob';
import { extractErrorMessage } from '../../utils/errors';

/**
 * Analytical Tracker Data Export Page
 */
const AnalysisExportPage = () => {
  const { user } = useAuth();
  const isViewer = user?.role === 'viewer';
  const { showToast } = useToast();
  const {
    authHeader,
    vaultConns,
    subscribeToJob,
    activeJobId,
    jobState,
    liveLogs,
    isStreaming,
    cancelActiveJob,
    resetJob,
  } = useDataManagementJob();

  const [sourceInstance, setSourceInstance] = useState(null);
  const [programs, setPrograms] = useState([]);
  const [loadingPrograms, setLoadingPrograms] = useState(false);
  const [selectedProgramId, setSelectedProgramId] = useState('');
  const [orgMode, setOrgMode] = useState('ALL');
  const [orgUnitId, setOrgUnitId] = useState('');
  const [orgUnits, setOrgUnits] = useState([]);
  const [loadingOrgUnits, setLoadingOrgUnits] = useState(false);
  const [orgSearchQuery, setOrgSearchQuery] = useState('');
  const [startDate, setStartDate] = useState('');
  const [endDate, setEndDate] = useState('');
  const [statusFilter, setStatusFilter] = useState('ALL');
  const [eventStatusFilter, setEventStatusFilter] = useState('ALL');
  const [displayMode, setDisplayMode] = useState('label');
  const [format, setFormat] = useState('csv');
  const [outputDir, setOutputDir] = useState('/data/exports');
  const [filename, setFilename] = useState('analysis_export.csv');
  const [loading, setLoading] = useState(false);

  const filteredOrgUnits = useMemo(() => {
    if (!orgSearchQuery.trim()) return orgUnits;
    const q = orgSearchQuery.toLowerCase().trim();
    return orgUnits.filter((ou) => {
      const name = (ou.name || ou.displayName || ou.display || '').toLowerCase();
      const id = (ou.id || '').toLowerCase();
      return name.includes(q) || id.includes(q);
    });
  }, [orgUnits, orgSearchQuery]);

  useEffect(() => {
    if (orgMode === 'SELECTED' && filteredOrgUnits.length > 0) {
      setOrgUnitId((prev) => (filteredOrgUnits.some((ou) => ou.id === prev) ? prev : filteredOrgUnits[0].id));
    }
  }, [filteredOrgUnits, orgMode]);

  const onlineInfo = vaultConns?.online;
  const offlineInfo = vaultConns?.offline;

  const fetchPrograms = useCallback(async (system) => {
    setLoadingPrograms(true);
    try {
      const res = await fetch(`/api/data-management/dhis2/programs?system=${system}`, {
        headers: authHeader(),
      });
      if (res.ok) {
        const data = await res.json();
        const progs = data.ok && Array.isArray(data.programs) ? data.programs : [];
        setPrograms(progs);
        if (progs.length > 0) {
          setSelectedProgramId((prev) => (progs.some((p) => p.id === prev) ? prev : progs[0].id));
        } else {
          setSelectedProgramId('');
        }
      }
    } catch (err) {
      console.warn('Failed to fetch programs for', system, err);
      setPrograms([]);
      setSelectedProgramId('');
    } finally {
      setLoadingPrograms(false);
    }
  }, [authHeader]);

  const fetchOrgUnits = useCallback(async (system) => {
    setLoadingOrgUnits(true);
    try {
      const res = await fetch(`/api/data-management/dhis2/org-units?system=${system}`, {
        headers: authHeader(),
      });
      if (res.ok) {
        const data = await res.json();
        const ous = data.org_units || [];
        setOrgUnits(ous);
        setOrgUnitId((prev) => (ous.some((ou) => ou.id === prev) ? prev : ous[0]?.id || ''));
      }
    } catch (err) {
      console.warn('Failed to fetch org units for', system, err);
    } finally {
      setLoadingOrgUnits(false);
    }
  }, [authHeader]);

  useEffect(() => {
    if (sourceInstance) {
      fetchOrgUnits(sourceInstance);
      fetchPrograms(sourceInstance);
    } else {
      setOrgUnits([]);
      setOrgUnitId('');
      setPrograms([]);
      setSelectedProgramId('');
    }
  }, [sourceInstance, fetchOrgUnits, fetchPrograms]);

  const handleExport = async () => {
    if (!sourceInstance) {
      showToast('Please select a source DHIS2 instance (Offline or Online)', 'error');
      return;
    }
    if (!selectedProgramId) {
      showToast('Please select a tracker program before starting export', 'error');
      return;
    }
    if (orgMode === 'SELECTED' && !orgUnitId) {
      showToast('Please select a specific organisation unit before starting export', 'error');
      return;
    }
    setLoading(true);
    const chosenProg = programs.find((p) => p.id === selectedProgramId);
    const chosenName = chosenProg?.name || selectedProgramId;
    try {
      const payload = {
        source_instance: sourceInstance,
        program_name: chosenName,
        program_id: selectedProgramId,
        org_unit_mode: orgMode,
        ou_mode: orgMode,
        org_unit_id: orgMode === 'SELECTED' ? orgUnitId : undefined,
        ou_ids: orgMode === 'SELECTED' && orgUnitId ? [orgUnitId] : [],
        start_date: startDate || undefined,
        end_date: endDate || undefined,
        status: statusFilter,
        status_filter: statusFilter,
        event_status: eventStatusFilter,
        event_status_filter: eventStatusFilter,
        display_mode: displayMode,
        format: format,
        output_format: format,
        output_dir: outputDir || undefined,
        filename: filename || undefined,
      };

      const res = await fetch('/api/data-management/analysis-export/run', {
        method: 'POST',
        headers: { ...authHeader(), 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });

      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(extractErrorMessage(data, 'Analytical export failed to start'));
      subscribeToJob(data.job_id);
      showToast(`Started analytical wide export job #${data.job_id}`, 'success');
    } catch (err) {
      showToast(err.message, 'error');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-6 w-full">
      <PageHeader
        title="Analytical Data Export"
        breadcrumbs={[
          { label: 'Data Management', href: '/data-management' },
          { label: 'Analytical Export' },
        ]}
      />

      <Card>
        <CardContent className="space-y-4">
          <FormSection step="1" title="Source & Program Scope">
            <div className="space-y-2">
              <label className="block text-xs font-bold text-slate-700 dark:text-slate-300">
                Source DHIS2 Instance
              </label>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <button
                  type="button"
                  onClick={() => setSourceInstance('dhis2_offline')}
                  className={`p-3 rounded-xl border text-left flex items-center justify-between transition-all cursor-pointer ${
                    sourceInstance === 'dhis2_offline'
                      ? 'border-teal-500 bg-teal-50/70 dark:bg-teal-950/30 ring-1 ring-teal-500'
                      : 'border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 hover:bg-slate-50 dark:hover:bg-slate-800/60'
                  }`}
                >
                  <div className="flex items-center gap-3">
                    <Laptop className="w-5 h-5 text-teal-600 dark:text-teal-400 shrink-0" />
                    <div>
                      <span className="font-semibold text-sm text-slate-800 dark:text-slate-100 block">Offline DHIS2</span>
                      <span className="font-mono text-xs text-slate-500 truncate block max-w-[220px]">
                        {offlineInfo?.effective_url || 'http://localhost:8080'}
                      </span>
                    </div>
                  </div>
                  <span className="text-xs font-medium px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400">
                    {offlineInfo?.source === 'env' ? 'Env' : 'Vault'}
                  </span>
                </button>

                <button
                  type="button"
                  onClick={() => setSourceInstance('dhis2_online')}
                  className={`p-3 rounded-xl border text-left flex items-center justify-between transition-all cursor-pointer ${
                    sourceInstance === 'dhis2_online'
                      ? 'border-teal-500 bg-teal-50/70 dark:bg-teal-950/30 ring-1 ring-teal-500'
                      : 'border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 hover:bg-slate-50 dark:hover:bg-slate-800/60'
                  }`}
                >
                  <div className="flex items-center gap-3">
                    <Globe className="w-5 h-5 text-emerald-600 dark:text-emerald-400 shrink-0" />
                    <div>
                      <span className="font-semibold text-sm text-slate-800 dark:text-slate-100 block">Online DHIS2</span>
                      <span className="font-mono text-xs text-slate-500 truncate block max-w-[220px]">
                        {onlineInfo?.effective_url || 'https://central.dhis2.org'}
                      </span>
                    </div>
                  </div>
                  <span className="text-xs font-medium px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400">
                    {onlineInfo?.source === 'env' ? 'Env' : 'Vault'}
                  </span>
                </button>
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-start">
              <Select
                label="Tracker Program"
                tooltip="Choose the DHIS2 Tracker program to export for analysis."
                value={selectedProgramId}
                onChange={(e) => setSelectedProgramId(e.target.value)}
                disabled={!sourceInstance || loadingPrograms || programs.length === 0}
                options={
                  !sourceInstance
                    ? [{ value: '', label: 'Select an instance to load programs' }]
                    : loadingPrograms
                    ? [{ value: '', label: 'Loading programs...' }]
                    : programs.length === 0
                    ? [{ value: '', label: 'No tracker programs found' }]
                    : programs.map((p) => ({
                        value: p.id,
                        label: p.name ? `${p.name} (${p.id})` : p.id,
                      }))
                }
              />

              <Select
                label="Organisation Unit Scope"
                tooltip="Export all facilities your account can access or narrow to one specific hospital."
                value={orgMode}
                onChange={(e) => {
                  setOrgMode(e.target.value);
                  if (e.target.value === 'ALL') setOrgSearchQuery('');
                }}
                options={[
                  { value: 'ALL', label: 'All Accessible Units' },
                  { value: 'SELECTED', label: 'Specific Organisation Unit' },
                ]}
              />

              {orgMode === 'SELECTED' && (
                <>
                  <TextInput
                    id="analysis_org_filter_input"
                    label="Filter Facilities"
                    placeholder="Type facility name or ID..."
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
                    disabled={orgUnits.length === 0}
                  />

                  <Select
                    label={`Target Facility (${filteredOrgUnits.length} found)`}
                    value={orgUnitId}
                    onChange={(e) => setOrgUnitId(e.target.value)}
                    options={
                      filteredOrgUnits.length > 0
                        ? filteredOrgUnits.map((o) => ({
                            value: o.id,
                            label: `${o.display || o.displayName || o.name} (${o.id})`,
                          }))
                        : [{ value: '', label: loadingOrgUnits ? 'Loading...' : 'No matches' }]
                    }
                  />
                </>
              )}
            </div>
          </FormSection>

          <FormSection step="2" title="Filters, Format & Date Range">
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4 items-start">
              <Select
                label="Enrollment Status"
                tooltip="Filter exported patients by enrollment completion status."
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
                options={[
                  { value: 'ALL', label: 'All Enrollments' },
                  { value: 'COMPLETED', label: 'Completed Only' },
                  { value: 'ACTIVE', label: 'Active Only' },
                ]}
              />

              <Select
                label="Event Status"
                tooltip="Filter exported stage events by their DHIS2 event status."
                value={eventStatusFilter}
                onChange={(e) => setEventStatusFilter(e.target.value)}
                options={[
                  { value: 'ALL', label: 'All Events' },
                  { value: 'COMPLETED', label: 'Completed Only' },
                  { value: 'ACTIVE', label: 'Active Only' },
                  { value: 'SCHEDULE', label: 'Scheduled Only' },
                ]}
              />

              <Select
                label="Data Elements & Options"
                tooltip="Export human-readable names/labels or raw DHIS2 option codes."
                value={displayMode}
                onChange={(e) => setDisplayMode(e.target.value)}
                options={[
                  { value: 'label', label: 'Label (Human-Readable)' },
                  { value: 'code', label: 'Code (DHIS2 Codes)' },
                ]}
              />
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-start">
              <DateInput
                label="Start Date"
                tooltip="Only include patient enrollments starting on or after this date (optional)."
                value={startDate}
                onChange={(e) => setStartDate(e.target.value)}
              />

              <DateInput
                label="End Date"
                tooltip="Only include patient enrollments up to this date (optional)."
                value={endDate}
                onChange={(e) => setEndDate(e.target.value)}
              />
            </div>
          </FormSection>

          <FormSection step="3" title="Output Destination">
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4 items-start">
              <div className="md:col-span-2">
                <DirectoryPicker
                  label="Output Directory"
                  tooltip="Folder where the exported analysis CSV file will be saved."
                  value={outputDir}
                  onChange={setOutputDir}
                />
              </div>

              <TextInput
                label="Output Filename"
                tooltip="Name of the exported CSV file created in the output folder."
                value={filename}
                onChange={(e) => setFilename(e.target.value)}
                placeholder="analysis_export.csv"
              />
            </div>
          </FormSection>

          <div className="flex justify-center pt-3 border-t border-slate-100 dark:border-slate-800">
            <Button
              variant="primary"
              icon={<Download className="w-4 h-4 mr-1.5" />}
              loading={loading}
              disabled={isViewer || !sourceInstance}
              onClick={handleExport}
            >
              Start Analytical Export
            </Button>
          </div>
        </CardContent>
      </Card>

      <JobPanel
        jobId={activeJobId}
        jobState={jobState}
        logs={liveLogs}
        isStreaming={isStreaming}
        onCancel={cancelActiveJob}
        onReset={resetJob}
        title="Analytical Export Progress"
        autoSaveOnComplete={String(outputDir || '').trim().toLowerCase().startsWith('[local')}
      />
    </div>
  );
};

export default AnalysisExportPage;
