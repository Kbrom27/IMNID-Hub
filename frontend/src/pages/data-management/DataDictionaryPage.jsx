import React, { useState, useEffect, useCallback } from 'react';
import { BookOpen, Laptop, Globe } from 'lucide-react';
import {
  PageHeader,
  Card,
  CardContent,
  Button,
  Select,
  TextInput,
  DirectoryPicker,
  FormSection,
  JobPanel,
} from '../../ui';
import { useToast } from '../../ui/ToastProvider';
import { useAuth } from '../../context/AuthContext';
import { useDataManagementJob } from './useDataManagementJob';
import { extractErrorMessage } from '../../utils/errors';

/**
 * Data Dictionary Page
 */
const DataDictionaryPage = () => {
  const { user } = useAuth();
  const isViewer = user?.role === 'viewer';
  const { showToast } = useToast();
  const {
    authHeader,
    subscribeToJob,
    activeJobId,
    jobState,
    liveLogs,
    isStreaming,
    cancelActiveJob,
    resetJob,
    vaultConns,
  } = useDataManagementJob();

  const offlineInfo = vaultConns?.offline;
  const onlineInfo = vaultConns?.online;

  const [sourceInstance, setSourceInstance] = useState(null);
  const [programs, setPrograms] = useState([]);
  const [loadingPrograms, setLoadingPrograms] = useState(false);
  const [selectedProgramId, setSelectedProgramId] = useState('');
  const [outputDir, setOutputDir] = useState('/data/exports');
  const [filename, setFilename] = useState('');
  const [loading, setLoading] = useState(false);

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

  useEffect(() => {
    if (sourceInstance) {
      fetchPrograms(sourceInstance);
    } else {
      setPrograms([]);
      setSelectedProgramId('');
    }
  }, [sourceInstance, fetchPrograms]);

  const handleExport = async () => {
    if (!sourceInstance) {
      showToast('Please select a source DHIS2 instance (Offline or Online)', 'error');
      return;
    }
    if (!selectedProgramId) {
      showToast('Please select a tracker program before generating dictionary', 'error');
      return;
    }
    setLoading(true);
    const chosenProg = programs.find((p) => p.id === selectedProgramId);
    const chosenName = chosenProg?.name || selectedProgramId;
    try {
      const res = await fetch('/api/data-management/data-dictionary/run', {
        method: 'POST',
        headers: { ...authHeader(), 'Content-Type': 'application/json' },
        body: JSON.stringify({
          source_instance: sourceInstance,
          program_name: chosenName,
          program_id: selectedProgramId,
          output_dir: outputDir,
          filename: filename || undefined,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(extractErrorMessage(data, 'Data dictionary generation failed'));
      subscribeToJob(data.job_id);
      showToast(`Generating dictionary for ${chosenName}...`, 'success');
    } catch (err) {
      showToast(err.message, 'error');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-6 w-full">
      <PageHeader
        title="DHIS2 Data Dictionary Generator"
        breadcrumbs={[
          { label: 'Data Management', href: '/data-management' },
          { label: 'Data Dictionary' },
        ]}
      />

      <Card>
        <CardContent className="space-y-5">
          {/* Step 1: Source Instance & Tracker Program */}
          <FormSection step="1" title="Source DHIS2 & Program">
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4 items-stretch">
              <button
                type="button"
                onClick={() => setSourceInstance('dhis2_offline')}
                className={`p-3 rounded-xl border text-left flex items-center justify-between transition-all h-full ${
                  sourceInstance === 'dhis2_offline'
                    ? 'border-teal-500 bg-teal-50/70 dark:bg-teal-950/30 ring-1 ring-teal-500'
                    : 'border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 hover:bg-slate-50 dark:hover:bg-slate-800/60'
                }`}
              >
                <div className="flex items-center gap-3 min-w-0">
                  <Laptop className="w-5 h-5 text-teal-600 dark:text-teal-400 shrink-0" />
                  <div className="min-w-0">
                    <span className="font-semibold text-sm text-slate-800 dark:text-slate-100 block">Offline DHIS2</span>
                    <span className="font-mono text-xs text-slate-500 truncate block max-w-[220px]">
                      {offlineInfo?.effective_url || 'http://localhost:8080'}
                    </span>
                  </div>
                </div>
                <span className="text-xs font-medium px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 shrink-0">
                  {offlineInfo?.source === 'env' ? 'Env' : 'Vault'}
                </span>
              </button>

              <button
                type="button"
                onClick={() => setSourceInstance('dhis2_online')}
                className={`p-3 rounded-xl border text-left flex items-center justify-between transition-all h-full ${
                  sourceInstance === 'dhis2_online'
                    ? 'border-teal-500 bg-teal-50/70 dark:bg-teal-950/30 ring-1 ring-teal-500'
                    : 'border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 hover:bg-slate-50 dark:hover:bg-slate-800/60'
                }`}
              >
                <div className="flex items-center gap-3 min-w-0">
                  <Globe className="w-5 h-5 text-emerald-600 dark:text-emerald-400 shrink-0" />
                  <div className="min-w-0">
                    <span className="font-semibold text-sm text-slate-800 dark:text-slate-100 block">Online DHIS2</span>
                    <span className="font-mono text-xs text-slate-500 truncate block max-w-[220px]">
                      {onlineInfo?.effective_url || 'https://central.dhis2.org'}
                    </span>
                  </div>
                </div>
                <span className="text-xs font-medium px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 shrink-0">
                  {onlineInfo?.source === 'env' ? 'Env' : 'Vault'}
                </span>
              </button>

              <Select
                label="Tracker Program"
                tooltip="Choose the DHIS2 tracker program whose attributes, stages, data elements, and option sets will be documented."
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
            </div>
          </FormSection>

          {/* Step 2: Output Destination */}
          <FormSection step="2" title="Output Destination">
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4 items-start">
              <div className="md:col-span-2">
                <DirectoryPicker
                  label="Output Directory"
                  tooltip="Folder where the generated Data Dictionary Excel workbook will be saved."
                  value={outputDir}
                  onChange={setOutputDir}
                />
              </div>

              <TextInput
                label="Output Filename"
                tooltip="Optional custom Excel filename (leave blank for automatic naming)."
                value={filename}
                onChange={(e) => setFilename(e.target.value)}
                placeholder="e.g. data_dictionary.xlsx"
              />
            </div>
          </FormSection>

          <div className="flex justify-center pt-2">
            <Button
              variant="primary"
              icon={<BookOpen className="w-4 h-4 mr-1.5" />}
              loading={loading}
              disabled={isViewer || !sourceInstance}
              onClick={handleExport}
            >
              Generate Data Dictionary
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
        title="Dictionary Generation Progress"
      />
    </div>
  );
};

export default DataDictionaryPage;
